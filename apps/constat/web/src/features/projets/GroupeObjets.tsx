// Spec 70 : un groupe d'objets versionnés de la barre (supports, tableaux de bord). Épingler, ordonner,
// renommer (titre affiché seulement), archiver avec « Annuler », supprimer (corbeille, toutes
// versions) ; l'état est écrit par le graphe `projet` dans `lignes.json` (décision 0020).
import { useState, useSyncExternalStore, type ReactNode } from "react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { creerEtatPartage } from "@/lib/etatPartage";
import type { EtatLigne } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { BandeauAnnuler, LienArchives, useArchivageAnnulable } from "./archivage";
import { GroupeLignes } from "./GroupeLignes";
import { LigneBarre } from "./LigneBarre";
import { SectionRepliable } from "./SectionRepliable";

const LONGUEUR_TITRE = 120;

/**
 * Supprimer passe par la file, qu'un tour de l'agent peut retenir. Hors du composant : replier la barre
 * pendant l'attente ne rend pas ses gestes à la ligne.
 */
const suppressionsEnCours = creerEtatPartage<ReadonlySet<string>>(new Set());

interface Objet extends EtatLigne {
  titre: string;
  version: number;
}

interface Props<T extends Objet> {
  projet: string;
  /** Clé de la section dans le stockage local. */
  cle: string;
  titre: string;
  /** « support » : complète les textes des menus et des boîtes (« le support « Bilan » »). */
  nom: string;
  icone: ReactNode;
  /** Tous les objets du projet, archivés compris (`ouvrir`). */
  objets: readonly T[];
  idDe: (objet: T) => string;
  /** Date ISO de la dernière activité : l'ordre sous les épinglés. */
  activite: (objet: T) => string;
  /** L'objet affiché dans le panneau. */
  ouvert: string | null;
  onOuvrir: (objet: T) => void;
  ecrire: (id: string, etat: EtatLigne & { titre?: string }) => Promise<unknown>;
  supprimer: (id: string) => Promise<unknown>;
  /** Relit le projet après une écriture. */
  onChange: () => Promise<void>;
  /** L'objet archivé ou supprimé était peut-être affiché : sa vue se ferme. */
  onRetire: (id: string) => void;
  /** Lance l'action, après confirmation si l'objet ouvert a une édition à perdre. */
  avantSortieEdition?: (action: () => void) => void;
  /** Dans l'en-tête, visible même quand le groupe est replié. */
  entete?: ReactNode;
  /** Quand aucun objet n'est montré, hors de la vue des archivés. */
  vide: ReactNode;
}

export function GroupeObjets<T extends Objet>({
  projet,
  cle,
  titre,
  nom,
  icone,
  objets,
  idDe,
  activite,
  ouvert,
  onOuvrir,
  ecrire: enregistrer,
  supprimer,
  onChange,
  onRetire,
  avantSortieEdition = (action) => action(),
  entete,
  vide,
}: Props<T>) {
  const [voirArchives, setVoirArchives] = useState(false);
  const [renommage, setRenommage] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  async function ecrire(id: string, etat: EtatLigne & { titre?: string }) {
    try {
      await enregistrer(id, etat);
      setErreur(null);
    } catch (e) {
      setErreur(messageErreur(e));
      throw e;
    } finally {
      await onChange().catch(() => undefined);
    }
  }

  const archivage = useArchivageAnnulable(
    (id, archive) => ecrire(id, { archive }),
    `${nom.charAt(0).toUpperCase()}${nom.slice(1)} archivé.`,
  );

  const enCours = useSyncExternalStore(suppressionsEnCours.abonner, suppressionsEnCours.lire);
  const cleDe = (id: string) => JSON.stringify([projet, cle, id]);
  const suppression = useSuppression<T>((objet) => {
    const id = idDe(objet);
    const marque = cleDe(id);
    suppressionsEnCours.changer((cles) => new Set(cles).add(marque));
    const relire = () => onChange().catch(() => undefined);
    void (async () => {
      try {
        await supprimer(id);
        setErreur(null);
        onRetire(id);
        // Relu avant de rendre la ligne : elle est partie, elle ne redevient pas active un instant.
        await relire();
      } catch (e) {
        setErreur(messageErreur(e));
        void relire();
      } finally {
        suppressionsEnCours.changer((cles) => new Set([...cles].filter((c) => c !== marque)));
      }
    })();
  });

  const archives = objets.filter((o) => o.archive === true);
  const vueArchives = voirArchives && archives.length > 0;
  const visibles = objets.filter((o) => (o.archive === true) === vueArchives);

  function archiver(objet: T) {
    const id = idDe(objet);
    if (objet.archive === true) {
      void ecrire(id, { archive: false }).catch(() => undefined);
      return;
    }
    // La vue de l'objet ne se ferme qu'une fois l'archivage enregistré.
    const lancer = () =>
      void archivage
        .archiver(id, objet.titre)
        .then(() => onRetire(id))
        .catch(() => undefined);
    if (id === ouvert) avantSortieEdition(lancer);
    else lancer();
  }

  async function finRenommage(objet: T, saisi: string | null) {
    setRenommage(null);
    const propre = saisi?.replace(/\s+/g, " ").trim() ?? "";
    if (propre === "" || propre === objet.titre) return;
    await ecrire(idDe(objet), { titre: propre }).catch(() => undefined);
  }

  // `GroupeLignes` veut un `id` par ligne.
  const lignes = visibles.map((objet) => ({ id: idDe(objet), ...etatDe(objet), objet }));

  return (
    <SectionRepliable
      cle={cle}
      titre={titre}
      compteur={objets.length - archives.length}
      entete={
        <>
          <LienArchives
            nombre={archives.length}
            actif={vueArchives}
            onBasculer={() => setVoirArchives(!vueArchives)}
          />
          {entete}
        </>
      }
    >
      {lignes.length > 0 ? (
        <GroupeLignes
          libelle={vueArchives ? `${titre} archivés` : titre}
          lignes={lignes}
          activite={({ objet }) => activite(objet)}
          triable={!vueArchives}
          onClasser={(id, etat) => ecrire(id, etat)}
          rendre={({ id, objet, epingle }) => (
            <LigneBarre
              key={id}
              id={id}
              libelleMenu={`Actions pour le ${nom} « ${objet.titre} »`}
              courant={id === ouvert}
              suspendue={enCours.has(cleDe(id))}
              renommage={
                renommage === id
                  ? {
                      libelle: `Nouveau titre du ${nom}`,
                      initial: objet.titre,
                      maxLength: LONGUEUR_TITRE,
                      onFin: (saisi) => void finRenommage(objet, saisi),
                    }
                  : null
              }
              onActiver={() => onOuvrir(objet)}
              actions={{
                epingle: objet.archive === true ? undefined : epingle === true,
                onEpingler: () =>
                  void ecrire(id, { epingle: epingle !== true }).catch(() => undefined),
                onRenommer: () => setRenommage(id),
                archive: objet.archive === true,
                onArchiver: () => archiver(objet),
                onSupprimer: () => suppression.demander(objet),
              }}
            >
              {icone}
              <span className="min-w-0 flex-1 truncate">{objet.titre}</span>
              {epingle === true ? <span className="sr-only">Épinglé</span> : null}
              <span className="shrink-0 text-caption text-mute">
                {enCours.has(cleDe(id)) ? "Suppression…" : `v${objet.version}`}
              </span>
            </LigneBarre>
          )}
        />
      ) : vueArchives ? (
        <p className="px-2 text-body-sm text-mute">Aucun {nom} archivé.</p>
      ) : (
        vide
      )}
      <BandeauAnnuler bandeau={archivage.bandeau} onAnnuler={() => void archivage.annuler()} />
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
      <ConfirmationSuppression
        suppression={suppression}
        nom={(objet) => objet.titre}
        texte={(objet) => ({
          titre: `Supprimer le ${nom} « ${objet.titre} » ?`,
          perte: `Le dossier du ${nom}, toutes versions comprises, est déplacé dans la corbeille du dossier des données, avec la date : rien n'est effacé et tu peux le récupérer à la main.`,
        })}
      />
    </SectionRepliable>
  );
}

/** L'agent rend `null` pour une clé d'ordre jamais écrite : `GroupeLignes` la veut absente. */
function etatDe({ epingle, archive, ordre }: EtatLigne): EtatLigne {
  return { epingle, archive, ordre: ordre ?? undefined };
}
