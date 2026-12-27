import { useState } from "react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { BandeauAnnuler, LienArchives } from "@/features/projets/archivage";
import {
  GroupeLignes,
  type EtatClassement,
  type ResultatClassement,
} from "@/features/projets/GroupeLignes";
import { LigneBarre } from "@/features/projets/LigneBarre";
import { SectionRepliable } from "@/features/projets/SectionRepliable";
import { LONGUEUR_TITRE_SAISI, type Conversation } from "@/lib/conversations";
import { classes, focusRing } from "@/lib/ui";
import type { EtatRecherche } from "./useConversations";
import {
  actionToucheFiltre,
  viderQuitteRecherche,
  aPastilleEnCours,
  messageResultatsRecherche,
  organiserConversations,
  type BandeauArchivage,
  type EtatTours,
} from "./liste";

export interface PropsConversations {
  conversations: Conversation[];
  /** Fil de la conversation en cours (null tant qu'elle n'a pas de message). */
  courante: string | null;
  erreur: string | null;
  aPlus: boolean;
  /** Nombre de conversations non archivées sur le serveur (absent : inconnu). */
  total?: number;
  tours: EtatTours;
  bandeau: BandeauArchivage | null;
  recherche: EtatRecherche | null;
  onOuvrir: (id: string) => void;
  onSupprimer: (id: string) => void;
  onRenommer: (id: string, titre: string) => Promise<boolean>;
  onEpingler: (id: string, epingle: boolean) => void;
  /** Spec 70 : épingle et clé d'ordre (glisser-déposer, Monter, Descendre, ⌥↑ et ⌥↓). */
  onClasser: (id: string, etat: EtatClassement) => ResultatClassement;
  onArchiver: (conversation: Conversation) => void;
  onDesarchiver: (id: string) => void;
  onAnnulerArchivage: () => void;
  onVoirPlus: () => void;
  onChercher: (requete: string) => void;
  onFermerRecherche: () => void;
}

const relatif = new Intl.RelativeTimeFormat("fr-FR", { numeric: "auto" });

const UNITES: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", 86_400_000],
  ["hour", 3_600_000],
  ["minute", 60_000],
];

/** « il y a 3 heures », « hier »… ; « à l'instant » sous la minute. */
export function dateRelative(iso: string, maintenant = Date.now()): string {
  const ecart = Date.parse(iso) - maintenant;
  if (Number.isNaN(ecart)) return "";
  for (const [unite, duree] of UNITES) {
    if (Math.abs(ecart) >= duree) return relatif.format(Math.round(ecart / duree), unite);
  }
  return "à l'instant";
}

const activite = (conversation: Conversation) => conversation.misAJour;

function ResultatsRecherche({
  recherche,
  onOuvrir,
  onFermer,
}: {
  recherche: EtatRecherche;
  onOuvrir: (id: string) => void;
  onFermer: () => void;
}) {
  const phrase = recherche.etat === "pret" ? messageResultatsRecherche(recherche.resultats) : null;
  return (
    <div className="grid gap-1">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-caption text-mute">Dans les messages</h3>
        <button
          type="button"
          onClick={onFermer}
          className={classes("rounded-sm px-1 text-caption text-link hover:underline", focusRing)}
        >
          Fermer la recherche
        </button>
      </div>
      <div role="status" className="text-body-sm text-mute">
        {recherche.etat === "chargement" ? "Recherche en cours…" : null}
        {recherche.etat === "erreur" ? recherche.message : null}
        {phrase}
        {recherche.etat === "pret" && recherche.resultats.length > 0
          ? `${recherche.resultats.length} ${recherche.resultats.length > 1 ? "conversations trouvées" : "conversation trouvée"}.`
          : null}
      </div>
      {recherche.etat === "pret" && recherche.resultats.length > 0 ? (
        <ul className="grid gap-1">
          {recherche.resultats.map((resultat) => (
            <li key={resultat.id}>
              <button
                type="button"
                onClick={() => onOuvrir(resultat.id)}
                className={classes(
                  "grid w-full min-w-0 rounded-sm px-2 py-1 text-left hover:bg-canvas-soft-2",
                  focusRing,
                )}
              >
                <span className="truncate text-body-sm text-ink">{resultat.titre}</span>
                <span className="text-caption text-mute">{dateRelative(resultat.misAJour)}</span>
                {/* Extrait d'un message : du texte, jamais interprété. */}
                <span className="text-caption break-words text-body">{resultat.extrait}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/**
 * Spec 69 : la recherche dans le projet (filtre des titres, Entrée cherche dans les messages)
 * au-dessus des groupes, puis le groupe « Conversations ».
 */
export function Conversations({
  conversations,
  courante,
  erreur,
  aPlus,
  total,
  tours,
  bandeau,
  recherche,
  onOuvrir,
  onSupprimer,
  onRenommer,
  onEpingler,
  onClasser,
  onArchiver,
  onDesarchiver,
  onAnnulerArchivage,
  onVoirPlus,
  onChercher,
  onFermerRecherche,
}: PropsConversations) {
  const [filtre, setFiltre] = useState("");
  const [archiveesVoulues, setVoirArchivees] = useState(false);
  const [refus, setRefus] = useState<string | null>(null);
  const [renommage, setRenommage] = useState<string | null>(null);
  const suppression = useSuppression<Conversation>((c) => onSupprimer(c.id));

  const nbArchivees = conversations.filter((c) => c.archive === true).length;
  const voirArchivees = archiveesVoulues && nbArchivees > 0;
  const { epinglees, autres } = organiserConversations(conversations, { filtre, voirArchivees });
  const visibles = [...epinglees, ...autres];

  async function finRenommage(conversation: Conversation, titre: string | null) {
    setRenommage(null);
    if (titre === null || titre.trim() === conversation.titre) return;
    await onRenommer(conversation.id, titre);
  }

  function ligne(conversation: Conversation) {
    const active = conversation.id === courante;
    const enCours = aPastilleEnCours(tours, conversation);
    const archivee = conversation.archive === true;
    return (
      <LigneBarre
        key={conversation.id}
        id={conversation.id}
        libelleMenu={`Actions pour la conversation « ${conversation.titre} »`}
        courant={active}
        renommage={
          renommage === conversation.id
            ? {
                libelle: "Nouveau titre de la conversation",
                initial: conversation.titre,
                maxLength: LONGUEUR_TITRE_SAISI,
                onFin: (titre) => void finRenommage(conversation, titre),
              }
            : null
        }
        onActiver={() => onOuvrir(conversation.id)}
        actions={{
          epingle: conversation.epingle === true,
          onEpingler: () => onEpingler(conversation.id, conversation.epingle !== true),
          onRenommer: () => setRenommage(conversation.id),
          archive: archivee,
          onArchiver: () => (archivee ? onDesarchiver(conversation.id) : onArchiver(conversation)),
          onSupprimer: () => suppression.demander(conversation),
        }}
      >
        <span className="grid min-w-0 flex-1">
          <span className={classes("truncate text-body-sm", active && "font-medium text-ink")}>
            {conversation.titre}
          </span>
          <span className="flex items-center gap-1.5 text-caption text-mute">
            {conversation.epingle === true ? <span className="sr-only">Épinglée. </span> : null}
            {archivee ? <span>Archivée</span> : null}
            <span>{dateRelative(conversation.misAJour)}</span>
            {enCours ? (
              <span className="flex items-center gap-1 text-ink">
                <span
                  aria-hidden
                  className="size-1.5 animate-pulse rounded-full bg-ink motion-reduce:animate-none"
                />
                tour en cours
              </span>
            ) : null}
          </span>
        </span>
      </LigneBarre>
    );
  }

  return (
    <>
      {conversations.length > 0 ? (
        <div className="grid gap-1">
          <Input
            type="search"
            aria-label="Filtrer les conversations"
            aria-describedby="aide-filtre-conversations"
            placeholder="Rechercher dans le projet"
            value={filtre}
            onChange={(event) => {
              setFiltre(event.target.value);
              setRefus(null);
              if (recherche && viderQuitteRecherche(event.target.value, recherche.requete)) {
                onFermerRecherche();
              }
            }}
            onKeyDown={(event) => {
              const action = actionToucheFiltre(
                { key: event.key, isComposing: event.nativeEvent.isComposing },
                filtre,
              );
              if (action.action === "aucune") return;
              event.preventDefault();
              if (action.action === "chercher") {
                setRefus(null);
                onChercher(action.requete);
              } else setRefus(action.message);
            }}
            className="h-7"
          />
          <p id="aide-filtre-conversations" className="text-caption text-mute">
            Filtre les titres ; Entrée cherche dans les messages.
          </p>
          <div role="status" className="empty:hidden text-body-sm text-mute">
            {refus}
          </div>
        </div>
      ) : null}

      <SectionRepliable
        cle="conversations"
        titre="Conversations"
        ouverteParDefaut
        montrer={filtre.trim() !== "" || recherche !== null}
        // Tout est chargé : le compte est exact ici. Sinon, seul le serveur le connaît.
        compteur={aPlus && total !== undefined ? total : conversations.length - nbArchivees}
        entete={
          <LienArchives
            nombre={nbArchivees}
            feminin
            actif={voirArchivees}
            onBasculer={() => setVoirArchivees(!voirArchivees)}
          />
        }
      >
        {recherche ? (
          <ResultatsRecherche
            recherche={recherche}
            onOuvrir={onOuvrir}
            onFermer={onFermerRecherche}
          />
        ) : visibles.length > 0 ? (
          <GroupeLignes
            libelle={voirArchivees ? "Conversations archivées" : "Conversations"}
            lignes={visibles}
            activite={activite}
            triable={!voirArchivees && filtre.trim() === ""}
            onClasser={onClasser}
            rendre={ligne}
          />
        ) : (
          <p className="px-2 text-body-sm text-mute">
            {conversations.length > 0 && voirArchivees
              ? "Aucune conversation archivée."
              : conversations.length > 0 && filtre.trim() !== ""
                ? aPlus
                  ? "Aucun titre ne correspond dans les conversations déjà chargées."
                  : "Aucun titre ne correspond au filtre."
                : "Aucune conversation pour l'instant."}
          </p>
        )}

        {aPlus && !recherche ? (
          <Button type="button" variant="outline" size="sm" onClick={onVoirPlus}>
            Voir plus
          </Button>
        ) : null}

        <BandeauAnnuler bandeau={bandeau} onAnnuler={onAnnulerArchivage} />

        {erreur ? (
          <p role="alert" className="text-body-sm text-error-deep">
            {erreur}
          </p>
        ) : null}

        <ConfirmationSuppression
          suppression={suppression}
          nom={(c) => c.titre}
          texte={(c) => ({
            titre: `Supprimer la conversation « ${c.titre} » ?`,
            perte:
              "Ses messages sont supprimés pour de bon. Les analyses et les supports du projet restent.",
          })}
        />
      </SectionRepliable>
    </>
  );
}
