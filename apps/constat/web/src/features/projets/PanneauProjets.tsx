import { useState } from "react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Input } from "@/components/ui/input";
import { dateRelative } from "@/features/conversations/Conversations";
import { pluriel } from "@/lib/format";
import type { EtatLigne, FicheProjet } from "@/lib/projets";
import { BandeauAnnuler, LienArchives, useArchivageAnnulable } from "./archivage";
import { GroupeLignes } from "./GroupeLignes";
import { LigneBarre } from "./LigneBarre";
import { afficherFiltreProjets, organiserProjets, voirArchivesEffectif } from "./listeProjets";
import { PastilleExemple } from "./PastilleExemple";

export const LONGUEUR_NOM_PROJET = 80;

export interface GestionProjets {
  /** Renomme ; rend vrai quand le nom est enregistré. */
  onRenommer: (id: string, nom: string) => Promise<boolean>;
  /** Épingle, archive ou ordre (décision 0020) : une clé absente laisse la valeur. */
  /** Rend `false` (ou rejette) si l'écriture échoue. */
  onDefinirEtat: (id: string, etat: EtatLigne) => void | boolean | Promise<void | boolean>;
  /** Déplace le projet dans la corbeille (confirmation retapée) ; rend vrai si c'est fait. */
  onSupprimer: (fiche: FicheProjet) => Promise<boolean>;
}

interface Props extends GestionProjets {
  /** Toutes les fiches, archivées comprises. */
  projets: FicheProjet[];
  projetId: string | null;
  onChoisir: (id: string) => void;
  /** Spec 69 : nombre de conversations par projet, compté par l'interface (absent : inconnu). */
  nbConversations?: Record<string, number>;
}

const activite = (projet: FicheProjet) => projet.derniere_activite ?? projet.cree_le;

/**
 * « il y a 3 jours · 2 conversations · 1 support » ; une partie inconnue est omise. La date d'abord :
 * la ligne se coupe par la fin, et c'est elle qu'on cherche.
 */
function resume(projet: FicheProjet, conversations: number | undefined): string {
  const parties: string[] = [];
  const date = projet.derniere_activite ? dateRelative(projet.derniere_activite) : "";
  if (date !== "") parties.push(date);
  if (conversations !== undefined) parties.push(pluriel(conversations, "conversation"));
  if (projet.nb_supports !== undefined) parties.push(pluriel(projet.nb_supports, "support"));
  return parties.join(" · ");
}

/**
 * Liste des projets de la barre (niveau 1, spec 69) : filtre au-delà de 8, épinglés en tête dans
 * leur ordre à la main (spec 70), « N archivés », menu de ligne.
 */
export function ListeProjets({
  projets,
  projetId,
  onChoisir,
  onRenommer,
  onDefinirEtat,
  onSupprimer,
  nbConversations,
}: Props) {
  const [filtre, setFiltre] = useState("");
  const [archivesVoulues, setVoirArchives] = useState(false);
  const [renommage, setRenommage] = useState<string | null>(null);
  const suppression = useSuppression<FicheProjet>((fiche) => void onSupprimer(fiche));
  const archivage = useArchivageAnnulable(async (id, archive) => {
    if ((await onDefinirEtat(id, { archive })) === false) throw new Error("Archivage refusé.");
  }, "Projet archivé.");

  const nbArchives = projets.filter((p) => p.archive === true).length;
  const voirArchives = voirArchivesEffectif(projets, archivesVoulues);
  const avecFiltre = afficherFiltreProjets(projets);
  const filtreActif = avecFiltre && filtre.trim() !== "";
  const { epingles, autres } = organiserProjets(projets, {
    filtre: avecFiltre ? filtre : "",
    voirArchives,
  });
  const visibles = [...epingles, ...autres];

  async function finRenommage(projet: FicheProjet, nom: string | null) {
    setRenommage(null);
    if (nom === null || nom.trim() === projet.nom) return;
    await onRenommer(projet.id, nom);
  }

  function archiver(projet: FicheProjet) {
    if (projet.archive === true) void onDefinirEtat(projet.id, { archive: false });
    else void archivage.archiver(projet.id, projet.nom).catch(() => undefined);
  }

  function ligne(projet: FicheProjet) {
    const courant = projet.id === projetId;
    const texte = resume(projet, nbConversations?.[projet.id]);
    return (
      <LigneBarre
        key={projet.id}
        id={projet.id}
        libelleMenu={`Actions pour le projet « ${projet.nom} »`}
        courant={courant}
        renommage={
          renommage === projet.id
            ? {
                libelle: "Nouveau nom du projet",
                initial: projet.nom,
                maxLength: LONGUEUR_NOM_PROJET,
                onFin: (nom) => void finRenommage(projet, nom),
              }
            : null
        }
        onActiver={() => onChoisir(projet.id)}
        actions={{
          epingle: projet.epingle === true,
          onEpingler: () => void onDefinirEtat(projet.id, { epingle: projet.epingle !== true }),
          onRenommer: () => setRenommage(projet.id),
          archive: projet.archive === true,
          onArchiver: () => archiver(projet),
          onSupprimer: () => suppression.demander(projet),
          libelleSupprimer: "Supprimer…",
        }}
      >
        <span className="grid min-w-0 flex-1">
          <span className="flex min-w-0 items-center gap-2">
            <span className="min-w-0 flex-1 truncate">{projet.nom}</span>
            {projet.epingle === true ? <span className="sr-only">Épinglé</span> : null}
            {projet.exemple ? <PastilleExemple /> : null}
          </span>
          {texte !== "" ? (
            <span className="truncate text-caption font-normal text-mute">{texte}</span>
          ) : null}
        </span>
      </LigneBarre>
    );
  }

  return (
    <>
      {avecFiltre || nbArchives > 0 ? (
        <div className="flex items-center gap-1">
          {avecFiltre ? (
            <Input
              type="search"
              aria-label="Filtrer les projets"
              placeholder="Filtrer"
              value={filtre}
              onChange={(event) => setFiltre(event.target.value)}
              className="h-7 flex-1"
            />
          ) : (
            <span className="flex-1" />
          )}
          <LienArchives
            nombre={nbArchives}
            actif={voirArchives}
            onBasculer={() => setVoirArchives(!voirArchives)}
          />
        </div>
      ) : null}
      {visibles.length > 0 ? (
        <GroupeLignes
          libelle={voirArchives ? "Projets archivés" : "Projets"}
          lignes={visibles}
          activite={activite}
          triable={!voirArchives && !filtreActif}
          onClasser={onDefinirEtat}
          rendre={ligne}
        />
      ) : projets.length > 0 ? (
        <p role="status" className="text-body-sm text-mute">
          {voirArchives
            ? "Aucun projet archivé."
            : filtre.trim() !== ""
              ? "Aucun projet ne correspond au filtre."
              : "Tous les projets sont archivés."}
        </p>
      ) : null}
      <BandeauAnnuler bandeau={archivage.bandeau} onAnnuler={() => void archivage.annuler()} />
      <ConfirmationSuppression
        suppression={suppression}
        nom={(fiche) => fiche.nom}
        retaper={(fiche) => fiche.nom}
        texte={(fiche) => ({
          titre: `Supprimer le projet « ${fiche.nom} » ?`,
          perte:
            "Le dossier du projet (sources, analyses, supports) est déplacé dans la corbeille du dossier des données, avec la date : rien n'est effacé et tu peux le récupérer à la main. Ses conversations ne seront plus listées.",
        })}
      />
    </>
  );
}
