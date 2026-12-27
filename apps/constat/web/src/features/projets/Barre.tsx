import { useEffect, useRef, type RefObject } from "react";
import { ChevronLeft, Settings, SquarePen } from "lucide-react";
import { Button } from "@/components/ui/button";
import type {
  FicheProjet,
  FicheSupport,
  FicheTableau,
  ProjetOuvert,
  SourceVerifiee,
} from "@/lib/projets";
import { Conversations, type PropsConversations } from "@/features/conversations/Conversations";
import { classes, focusRing } from "@/lib/ui";
import { useSortie } from "@/lib/useSortie";
import { estMac } from "@/features/parametres/rubriques";
import { NouveauProjet } from "./NouveauProjet";
import type { SuiteDepot } from "./accueil";
import { ListeProjets, type GestionProjets } from "./PanneauProjets";
import { Sources } from "./Sources";
import { Supports } from "./Supports";
import { Tableaux } from "./Tableaux";

/**
 * Spec 69 : niveau affiché par la barre. `anime` : le passage vient d'un clic (pas du clavier ni
 * de la palette). `focus` : le focus suit (entrée sur « Projets », sortie sur la ligne quittée).
 */
export interface NiveauBarre {
  niveau: 1 | 2;
  anime: boolean;
  focus: boolean;
}

interface Props {
  projets: FicheProjet[];
  projetId: string | null;
  ouvert: ProjetOuvert | null;
  erreur: string | null;
  supportOuvert: string | null;
  niveau: NiveauBarre;
  /** Revient à la liste des projets (bouton « Projets ») ; rien d'autre ne change. */
  onSortir: () => void;
  /** Ligne d'un projet cliquée : le projet ouvert, on y rentre ; un autre, on en change. */
  onEntrer: (id: string) => void;
  onCreer: (nom: string) => Promise<void>;
  onNouvelleConversation: () => void;
  onRafraichir: () => Promise<void>;
  onOuvrirSupport: (fiche: FicheSupport) => void;
  /**
   * Avant d'archiver le support ouvert, de rejouer ou de créer un projet : confirme s'il y a une
   * édition à perdre.
   */
  avantSortieEdition: (action: () => void) => void;
  /** Le support archivé ou supprimé était peut-être affiché : sa vue se ferme. */
  onSupportRetire: (support: string) => void;
  /**
   * Un rejeu lancé sous une source vient de publier une version : relire le projet, et l'afficher ou
   * l'annoncer si une édition est ouverte.
   */
  onSupportPublie: (fiche: FicheSupport) => void;
  /** Spec 112 : le tableau de bord affiché, et ce que fait son groupe. */
  tableaux: {
    ouvert: string | null;
    onOuvrir: (fiche: FicheTableau) => void;
    /** Le tableau archivé ou supprimé était peut-être affiché : son panneau se ferme. */
    onRetire: (tableau: string) => void;
    /** Ouvre le catalogue des trames. */
    onNouveau: () => void;
  };
  /** Sans rubrique : la dernière retenue. Avec : lien direct (spec 13). */
  onOuvrirParametres: (rubrique?: string) => void;
  /** Dernière vérification des sources liées du projet ouvert (spec 90). */
  sourcesVerifiees: SourceVerifiee[];
  /** Bouton « Paramètres » : reprend le focus quand la fenêtre se ferme. */
  roueRef: RefObject<HTMLButtonElement | null>;
  /** Classeurs déposés sur l'accueil, dont il reste à choisir les feuilles (spec 45). */
  feuillesInitiales?: SuiteDepot["feuilles"];
  /** Renommer, épingler, archiver, supprimer, ordonner un projet (specs 46, 70). */
  gestionProjets: GestionProjets;
  /** Spec 69 : nombre de conversations par projet, compté par l'interface. */
  nbConversations?: Record<string, number>;
  conversations: PropsConversations;
}

const ligne = classes("w-full rounded-sm px-2 py-1 text-left text-body-sm", focusRing);
const DUREE_SORTIE = 150;
const NIVEAU =
  "col-start-1 row-start-1 grid min-h-0 grid-cols-1 content-start gap-3 overflow-x-hidden overflow-y-auto overscroll-contain p-4";

/** Classes d'un niveau : il entre depuis son côté ou sort vers lui (24 px et fondu). */
function mouvement(cote: "gauche" | "droite", entre: boolean, sort: boolean): string | false {
  if (sort) {
    return classes(
      "pointer-events-none animate-out fade-out-0 duration-150 ease-out fill-mode-forwards motion-reduce:animate-none",
      cote === "gauche" ? "slide-out-to-left-6" : "slide-out-to-right-6",
    );
  }
  return (
    entre &&
    classes(
      "animate-in fade-in-0 duration-220 ease-out motion-reduce:animate-none",
      cote === "gauche" ? "slide-in-from-left-6" : "slide-in-from-right-6",
    )
  );
}

export function Barre({
  projets,
  projetId,
  ouvert,
  erreur,
  supportOuvert,
  niveau,
  onSortir,
  onEntrer,
  onCreer,
  onNouvelleConversation,
  onRafraichir,
  onOuvrirSupport,
  avantSortieEdition,
  onSupportRetire,
  onSupportPublie,
  tableaux,
  onOuvrirParametres,
  sourcesVerifiees,
  roueRef,
  feuillesInitiales,
  gestionProjets,
  nbConversations,
  conversations,
}: Props) {
  const auNiveau2 = niveau.niveau === 2 && projetId !== null;
  const niveau1 = useRef<HTMLDivElement>(null);
  const retour = useRef<HTMLButtonElement>(null);
  // Le niveau quitté reste affiché (inerte) le temps de sa sortie, quand le passage s'anime.
  const sortie1 = useSortie(auNiveau2 ? null : "projets", DUREE_SORTIE);
  const sortie2 = useSortie(auNiveau2 ? "projet" : null, DUREE_SORTIE);
  const sort1 = niveau.anime && sortie1.sortie;
  const sort2 = niveau.anime && sortie2.sortie;
  const nomProjet =
    ouvert?.id === projetId ? ouvert.nom : (projets.find((p) => p.id === projetId)?.nom ?? "");
  const contenu = ouvert && ouvert.id === projetId ? ouvert : null;

  // Focus d'entrée et de sortie (spec 69), seulement pour un passage demandé par l'utilisateur.
  const vu = useRef(niveau);
  useEffect(() => {
    if (vu.current === niveau) return;
    vu.current = niveau;
    if (!niveau.focus) return;
    if (auNiveau2) {
      retour.current?.focus();
      return;
    }
    const lignes = niveau1.current?.querySelectorAll<HTMLElement>("[data-ligne]") ?? [];
    [...lignes].find((l) => l.dataset.ligne === projetId)?.focus();
  }, [niveau, auNiveau2, projetId]);

  return (
    <aside aria-label="Projet" className="flex h-full flex-col border-r border-hairline bg-canvas">
      <div className="grid min-h-0 flex-1 grid-cols-1 grid-rows-1 overflow-hidden">
        <div
          ref={niveau1}
          data-groupe=""
          inert={auNiveau2}
          hidden={auNiveau2 && !sort1}
          className={classes(NIVEAU, mouvement("gauche", niveau.anime && !auNiveau2, sort1))}
        >
          {/* Reprend le focus après la suppression du dernier projet. */}
          <h2
            data-titre-groupe=""
            tabIndex={-1}
            className={classes("rounded-sm text-body-sm-strong text-ink", focusRing)}
          >
            Projets
          </h2>
          <NouveauProjet onCreer={onCreer} avantSortieEdition={avantSortieEdition} />
          <ListeProjets
            projets={projets}
            projetId={projetId}
            onChoisir={onEntrer}
            onRenommer={gestionProjets.onRenommer}
            onDefinirEtat={gestionProjets.onDefinirEtat}
            onSupprimer={gestionProjets.onSupprimer}
            nbConversations={nbConversations}
          />
          {erreur ? (
            <p role="alert" className="text-body-sm text-error-deep">
              {erreur}
            </p>
          ) : null}
        </div>

        {projetId !== null ? (
          <div
            inert={!auNiveau2}
            hidden={!auNiveau2 && !sort2}
            className={classes(NIVEAU, mouvement("droite", niveau.anime && auNiveau2, sort2))}
          >
            <div className="flex min-w-0 items-center gap-1">
              <button
                ref={retour}
                type="button"
                onClick={onSortir}
                className={classes(
                  "flex shrink-0 items-center gap-0.5 rounded-sm py-0.5 pr-1.5 text-body-sm text-mute hover:bg-canvas-soft-2 hover:text-ink",
                  focusRing,
                )}
              >
                <ChevronLeft aria-hidden className="size-4" />
                Projets
              </button>
              <span aria-hidden className="text-body-sm text-mute">
                /
              </span>
              <h2 className="min-w-0 flex-1 truncate text-body-sm-strong text-ink">{nomProjet}</h2>
            </div>
            <Button type="button" variant="outline" onClick={onNouvelleConversation}>
              <SquarePen aria-hidden />
              Nouvelle conversation
            </Button>
            {/* Un autre projet : ni filtre ni renommage du précédent. */}
            <Conversations key={projetId} {...conversations} />
            {contenu ? (
              <>
                <Supports
                  projet={contenu.id}
                  supports={contenu.supports}
                  supportOuvert={supportOuvert}
                  onOuvrir={onOuvrirSupport}
                  onChange={onRafraichir}
                  onRetire={onSupportRetire}
                  avantSortieEdition={avantSortieEdition}
                />
                <Tableaux
                  projet={contenu.id}
                  tableaux={contenu.tableaux_de_bord ?? []}
                  tableauOuvert={tableaux.ouvert}
                  onOuvrir={tableaux.onOuvrir}
                  onChange={onRafraichir}
                  onRetire={tableaux.onRetire}
                  onNouveau={tableaux.onNouveau}
                />
                <Sources
                  // Un rejeu ou un dépôt fini après un changement de projet ne se dit pas dans l'autre.
                  key={contenu.id}
                  projet={contenu.id}
                  sources={contenu.sources}
                  contrats={contenu.contrats}
                  automatisations={contenu.automatisations}
                  qualite={contenu.qualite}
                  onOuvrirSupport={onSupportPublie}
                  avantSortieEdition={avantSortieEdition}
                  onChange={onRafraichir}
                  onOuvrirParametres={onOuvrirParametres}
                  feuillesInitiales={feuillesInitiales}
                  liens={contenu.liens}
                  verifiees={sourcesVerifiees}
                />
              </>
            ) : null}
            {erreur ? (
              <p role="alert" className="text-body-sm text-error-deep">
                {erreur}
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
      <div className="shrink-0 border-t border-hairline p-2">
        <button
          ref={roueRef}
          type="button"
          onClick={() => onOuvrirParametres()}
          className={classes(ligne, "flex items-center gap-2 hover:bg-canvas-soft-2")}
        >
          <Settings aria-hidden className="size-4 shrink-0 text-mute" />
          <span className="min-w-0 flex-1">Paramètres</span>
          <kbd className="font-sans text-caption text-mute">{estMac() ? "⌘," : "Ctrl+,"}</kbd>
        </button>
      </div>
    </aside>
  );
}
