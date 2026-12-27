// Visionneuse d'un support (spec 55) : une diapositive 16:9 à l'échelle du conteneur, la
// pellicule, les flèches du clavier, plein écran et « Présenter » sur le conteneur. En plein
// écran, les contrôles d'édition (`controles`) et l'édition au clic (`edition`) sont masqués.
// Spec 89 : en édition, les vignettes des diapositives de contenu se glissent-déposent.

import {
  memo,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type DragEvent,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
  type RefObject,
} from "react";
import { ChevronLeft, ChevronRight, Maximize2, Minimize2, Presentation } from "lucide-react";
import { cn } from "./classes";
import { Button } from "@/components/ui/button";
import { inactif } from "@/lib/ui";
import { Diapositive } from "./composants/Diapositive";
import type { ContexteDiapo } from "./composants/gabarits";
import { ContexteEdition, type EditionTextes } from "./composants/rendu";
import { HAUTEUR_DIAPO, LARGEUR_DIAPO, echelle } from "./miseEnPage";
import {
  cheminCorrespondant,
  cheminVoisin,
  cleDiapositive,
  indexDuChemin,
  titresDeSection,
} from "./navigation";
import { chargerPolices, policesDeMarque } from "./polices";
import { logoAffichable, variablesDeMarque } from "./theme";
import type { Diapositive as TypeDiapositive, Support } from "./types";

/** Largeur d'une vignette de la pellicule, en pixels. */
const LARGEUR_VIGNETTE = 160;
const ECHELLE_VIGNETTE = LARGEUR_VIGNETTE / LARGEUR_DIAPO;

/** Type du glisser d'une vignette : distinct des fichiers (`Files`) que la fenêtre reçoit. */
const TYPE_GLISSER = "application/x-constat-diapositive";
const RE_INTERCALAIRE = /^sections\[\d+\]$/;

const TOUCHES_SUIVANT = new Set(["ArrowRight", "ArrowDown", "PageDown", " "]);
const TOUCHES_PRECEDENT = new Set(["ArrowLeft", "ArrowUp", "PageUp"]);

function cleDe(diapositive: TypeDiapositive | undefined): string | null {
  return diapositive ? cleDiapositive(diapositive) : null;
}

/** Contextes de chaque diapositive (numéro, section), calculés une fois par support. */
export function useContextes(support: Support, logo: string | null): ContexteDiapo[] {
  return useMemo(() => {
    const sections = titresDeSection(support.diapositives);
    const total = support.diapositives.length;
    return support.diapositives.map((d, i) => ({
      support,
      logo,
      numero: i + 1,
      total,
      section: sections.get(d.chemin) ?? null,
    }));
  }, [support, logo]);
}

function abonnerPleinEcran(rappel: () => void): () => void {
  document.addEventListener("fullscreenchange", rappel);
  return () => document.removeEventListener("fullscreenchange", rappel);
}

function usePleinEcran(element: RefObject<HTMLElement | null>): boolean {
  return useSyncExternalStore(
    abonnerPleinEcran,
    () => element.current !== null && document.fullscreenElement === element.current,
    () => false,
  );
}

function useTaille(element: RefObject<HTMLElement | null>): { largeur: number; hauteur: number } {
  const [taille, setTaille] = useState({ largeur: 0, hauteur: 0 });
  useLayoutEffect(() => {
    const cible = element.current;
    if (!cible) return;
    const observateur = new ResizeObserver(([entree]) => {
      if (!entree) return;
      const { width, height } = entree.contentRect;
      setTaille((avant) =>
        avant.largeur === width && avant.hauteur === height
          ? avant
          : { largeur: width, hauteur: height },
      );
    });
    observateur.observe(cible);
    return () => observateur.disconnect();
  }, [element]);
  return taille;
}

/**
 * Glisser-déposer des vignettes (spec 89). `deplacables` : chemins des diapositives de contenu de
 * la demande (`possibles.diapositives`) ; couverture, sommaire, conclusion et synthèse construite
 * n'y sont pas. `onDeplacer(chemin, vers)` : `vers` est une diapositive (placée juste avant elle).
 */
export interface Deplacement {
  deplacables: ReadonlySet<string>;
  onDeplacer: (chemin: string, vers: string) => void;
}

/** `vers` d'un dépôt sur la vignette `cible`, ou `null` si elle ne reçoit pas `chemin`. */
function versDuDepot(
  deplacables: ReadonlySet<string>,
  chemin: string,
  cible: string,
): string | null {
  const vers = RE_INTERCALAIRE.test(cible)
    ? `${cible}.diapositives[0]`
    : deplacables.has(cible)
      ? cible
      : null;
  return vers === chemin ? null : vers;
}

/** Commandes du diaporama pour son parent (palette, raccourci). */
export interface CommandesDiaporama {
  pleinEcran: () => void;
  presenter: () => void;
}

export interface PropsDiaporama {
  support: Support;
  /** Copie du logo de la version (adresse `data:`), ou `null`. */
  logo: string | null;
  /** Chemin affiché (mode contrôlé, pour synchroniser deux versions) ; sinon interne. */
  chemin?: string | null;
  onChemin?: (chemin: string) => void;
  /** Contrôles d'édition : masqués en plein écran et en présentation. */
  controles?: ReactNode;
  /** Édition au clic des textes de la diapositive affichée ; ignorée en plein écran. */
  edition?: EditionTextes | null;
  /** Glisser-déposer des vignettes (édition, spec 89) ; ignoré en plein écran. */
  deplacement?: Deplacement | null;
  /** Faux : ni « Plein écran » ni « Présenter » (comparaison de deux versions). */
  pleinEcranPermis?: boolean;
  /** Faux : sans pellicule (comparaison de deux versions, où la place manque). */
  pellicule?: boolean;
  ref?: Ref<CommandesDiaporama>;
  className?: string;
}

export function Diaporama({
  support,
  logo,
  chemin,
  onChemin,
  controles,
  edition = null,
  deplacement = null,
  pleinEcranPermis = true,
  pellicule = true,
  ref,
  className,
}: PropsDiaporama) {
  const diapositives = support.diapositives;
  const [cheminInterne, setCheminInterne] = useState<string | null>(null);
  const courant = cheminCorrespondant(diapositives, chemin !== undefined ? chemin : cheminInterne);
  const index = Math.max(0, indexDuChemin(diapositives, courant));
  const diapo = diapositives[index];

  const logoSur = logoAffichable(logo);
  const variables = useMemo(() => variablesDeMarque(support.marque), [support.marque]);
  const contextes = useContextes(support, logoSur);

  // Spec 88 : les fichiers des polices de la marque, chargés à la demande (fichiers locaux).
  useEffect(() => {
    void chargerPolices(policesDeMarque(support.marque));
  }, [support.marque]);

  const conteneur = useRef<HTMLDivElement>(null);
  const scene = useRef<HTMLDivElement>(null);
  const pleinEcran = usePleinEcran(conteneur);
  const [presentation, setPresentation] = useState(false);
  const enPresentation = pleinEcran && presentation;
  const taille = useTaille(scene);
  const facteur = echelle(taille.largeur, taille.hauteur);
  // Hors présentation, une marge autour de la diapositive laisse voir son ombre.
  const affichage = facteur * (enPresentation ? 1 : 0.96);

  // Le bouton cliqué disparaît en plein écran : le clavier doit rester sur le diaporama.
  useEffect(() => {
    if (pleinEcran) conteneur.current?.focus();
  }, [pleinEcran, enPresentation]);

  const aller = useCallback(
    (cible: string | null) => {
      if (cible === null) return;
      if (onChemin) onChemin(cible);
      else setCheminInterne(cible);
    },
    [onChemin],
  );

  const surTouche = (evenement: KeyboardEvent<HTMLDivElement>) => {
    // Une touche déjà prise (flèche qui ouvre un menu des contrôles) ne navigue pas.
    if (evenement.defaultPrevented) return;
    const cible = evenement.target as HTMLElement;
    // Un menu ouvert depuis `controles` vit dans un portail : ses touches remontent l'arbre
    // React mais pas le DOM du diaporama. Elles, et celles d'un champ, ne naviguent pas.
    if (!evenement.currentTarget.contains(cible)) return;
    if (
      cible.closest(
        "input, textarea, select, [contenteditable='true'], [role='menu'], [role='listbox']",
      )
    )
      return;
    // Espace active le bouton qui a le focus ; il ne fait avancer que depuis le diaporama même.
    if (evenement.key === " " && cible !== evenement.currentTarget) return;
    let suivant: string | null;
    if (TOUCHES_SUIVANT.has(evenement.key)) suivant = cheminVoisin(diapositives, courant, 1);
    else if (TOUCHES_PRECEDENT.has(evenement.key))
      suivant = cheminVoisin(diapositives, courant, -1);
    else if (evenement.key === "Home") suivant = cleDe(diapositives[0]);
    else if (evenement.key === "End") suivant = cleDe(diapositives.at(-1));
    else return;
    evenement.preventDefault();
    aller(suivant);
  };

  const basculerPleinEcran = async (modePresentation: boolean) => {
    const element = conteneur.current;
    if (!element) return;
    if (pleinEcran) {
      if (presentation === modePresentation) await document.exitFullscreen();
      else setPresentation(modePresentation);
      return;
    }
    setPresentation(modePresentation);
    await element.requestFullscreen();
    element.focus();
  };

  useImperativeHandle(ref, () => ({
    pleinEcran: () => void basculerPleinEcran(false).catch(() => undefined),
    presenter: () => void basculerPleinEcran(true).catch(() => undefined),
  }));

  if (!diapo) {
    return <p className="text-body-sm text-muted-foreground">Ce support n'a aucune diapositive.</p>;
  }
  const contexte = contextes[index] as ContexteDiapo;

  return (
    <div
      ref={conteneur}
      tabIndex={0}
      onKeyDown={surTouche}
      aria-roledescription="diaporama"
      aria-label={support.titre}
      className={cn(
        "flex min-h-0 min-w-0 flex-col gap-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
        !pleinEcran && "rounded-md",
        pleinEcran && !enPresentation && "bg-canvas-soft p-4",
        className,
      )}
      // En présentation, les bandes autour de la diapositive prennent son fond : aucun cadre.
      style={enPresentation ? { background: variables["--color-canvas"] } : undefined}
    >
      {enPresentation ? null : (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-1">
            {/* Au bout, `aria-disabled` : `disabled` perdrait le focus, et les flèches avec lui. */}
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Diapositive précédente"
              aria-disabled={index === 0 || undefined}
              className={inactif}
              onClick={() => aller(cheminVoisin(diapositives, courant, -1))}
            >
              <ChevronLeft />
            </Button>
            <span
              className="min-w-14 text-center text-body-sm text-muted-foreground tabular-nums"
              aria-live="polite"
            >
              {index + 1} / {diapositives.length}
            </span>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Diapositive suivante"
              aria-disabled={index === diapositives.length - 1 || undefined}
              className={inactif}
              onClick={() => aller(cheminVoisin(diapositives, courant, 1))}
            >
              <ChevronRight />
            </Button>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {pleinEcran ? null : controles}
            {pleinEcranPermis ? (
              <>
                <Button variant="outline" size="sm" onClick={() => void basculerPleinEcran(false)}>
                  {pleinEcran ? <Minimize2 /> : <Maximize2 />}
                  {pleinEcran ? "Quitter le plein écran" : "Plein écran"}
                </Button>
                <Button size="sm" onClick={() => void basculerPleinEcran(true)}>
                  <Presentation />
                  Présenter
                </Button>
              </>
            ) : null}
          </div>
        </div>
      )}

      <div
        ref={scene}
        className={cn(
          "relative flex min-h-0 flex-1 items-center justify-center overflow-hidden",
          enPresentation ? "" : "rounded-md bg-canvas-soft-2",
        )}
      >
        {facteur > 0 ? (
          <div
            className={cn("overflow-hidden", enPresentation ? "" : "rounded-sm shadow-level-3")}
            style={{ width: LARGEUR_DIAPO * affichage, height: HAUTEUR_DIAPO * affichage }}
          >
            <div className="origin-top-left" style={{ transform: `scale(${affichage})` }}>
              <ContexteEdition value={pleinEcran ? null : edition}>
                <Diapositive diapositive={diapo} contexte={contexte} variables={variables} />
              </ContexteEdition>
            </div>
          </div>
        ) : null}
      </div>

      {enPresentation || !pellicule ? null : (
        <Pellicule
          diapositives={diapositives}
          contextes={contextes}
          variables={variables}
          index={index}
          onChoisir={aller}
          deplacement={pleinEcran ? null : deplacement}
        />
      )}
    </div>
  );
}

const Pellicule = memo(function Pellicule({
  diapositives,
  contextes,
  variables,
  index,
  onChoisir,
  deplacement,
}: {
  diapositives: readonly TypeDiapositive[];
  contextes: ContexteDiapo[];
  variables: Record<string, string>;
  index: number;
  onChoisir: (chemin: string) => void;
  deplacement: Deplacement | null;
}) {
  const liste = useRef<HTMLOListElement>(null);
  // Diapositive glissée et vignette survolée qui la recevrait (clé de navigation).
  const [glisse, setGlisse] = useState<string | null>(null);
  const [survol, setSurvol] = useState<string | null>(null);

  const finirGlisser = () => {
    setGlisse(null);
    setSurvol(null);
  };

  const proprietesGlisser = (diapositive: TypeDiapositive, cle: string) => {
    if (!deplacement) return {};
    const { deplacables, onDeplacer } = deplacement;
    const recoit = (evenement: DragEvent<HTMLLIElement>) =>
      glisse !== null &&
      evenement.dataTransfer.types.includes(TYPE_GLISSER) &&
      versDuDepot(deplacables, glisse, diapositive.chemin) !== null;
    return {
      draggable: deplacables.has(diapositive.chemin),
      onDragStart: (evenement: DragEvent<HTMLLIElement>) => {
        evenement.dataTransfer.setData(TYPE_GLISSER, diapositive.chemin);
        evenement.dataTransfer.effectAllowed = "move";
        setGlisse(diapositive.chemin);
      },
      onDragEnd: finirGlisser,
      onDragOver: (evenement: DragEvent<HTMLLIElement>) => {
        if (!recoit(evenement)) return;
        evenement.preventDefault();
        evenement.dataTransfer.dropEffect = "move";
        if (survol !== cle) setSurvol(cle);
      },
      onDragLeave: (evenement: DragEvent<HTMLLIElement>) => {
        // Passer d'un enfant à l'autre de la vignette n'est pas la quitter.
        if (evenement.currentTarget.contains(evenement.relatedTarget as Node | null)) return;
        setSurvol((s) => (s === cle ? null : s));
      },
      onDrop: (evenement: DragEvent<HTMLLIElement>) => {
        const vers = glisse === null ? null : versDuDepot(deplacables, glisse, diapositive.chemin);
        finirGlisser();
        if (glisse === null || vers === null) return;
        evenement.preventDefault();
        onDeplacer(glisse, vers);
      },
    };
  };

  // Garde la vignette courante visible, sans faire défiler la page.
  useEffect(() => {
    const element = liste.current;
    const vignette = element?.children[index] as HTMLElement | undefined;
    if (!element || !vignette) return;
    const gauche = vignette.offsetLeft - element.offsetLeft;
    if (
      gauche < element.scrollLeft ||
      gauche + vignette.offsetWidth > element.scrollLeft + element.clientWidth
    ) {
      element.scrollLeft = gauche - (element.clientWidth - vignette.offsetWidth) / 2;
    }
  }, [index]);

  return (
    <ol
      ref={liste}
      aria-label="Pellicule"
      className="flex min-w-0 shrink-0 gap-3 overflow-x-auto px-1 pt-1 pb-2"
    >
      {diapositives.map((diapositive, i) => {
        const cle = cleDiapositive(diapositive);
        const intercalaire = RE_INTERCALAIRE.test(diapositive.chemin);
        return (
          <li
            key={cle}
            {...proprietesGlisser(diapositive, cle)}
            className={cn(
              "relative shrink-0 transition-opacity duration-150 ease-out motion-reduce:transition-none",
              // Indicateur de dépôt : un trait avant la vignette (après un intercalaire, où la
              // diapositive deviendra la première de sa section).
              "before:pointer-events-none before:absolute before:inset-y-0 before:w-0.5 before:rounded-full before:bg-ring before:opacity-0 before:transition-opacity before:duration-150 before:ease-out motion-reduce:before:transition-none",
              intercalaire ? "before:-right-2" : "before:-left-2",
              survol === cle && "before:opacity-100",
              glisse !== null && glisse === diapositive.chemin && "opacity-50",
              deplacement?.deplacables.has(diapositive.chemin) && "cursor-grab",
            )}
          >
            <Vignette
              diapositive={diapositive}
              contexte={contextes[i] as ContexteDiapo}
              variables={variables}
              courante={i === index}
              onChoisir={onChoisir}
            />
          </li>
        );
      })}
    </ol>
  );
});

const Vignette = memo(function Vignette({
  diapositive,
  contexte,
  variables,
  courante,
  onChoisir,
}: {
  diapositive: TypeDiapositive;
  contexte: ContexteDiapo;
  variables: Record<string, string>;
  courante: boolean;
  onChoisir: (chemin: string) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onChoisir(cleDiapositive(diapositive))}
      aria-current={courante ? "true" : undefined}
      aria-label={`Diapositive ${contexte.numero}`}
      className={cn(
        "block overflow-hidden rounded-sm shadow-level-1 transition-[scale] duration-160 ease-out outline-none",
        "focus-visible:ring-3 focus-visible:ring-ring/50 motion-safe:active:scale-97 motion-reduce:transition-none",
        courante ? "ring-2 ring-ring" : "ring-1 ring-hairline hover:ring-ring/50",
      )}
      style={{ width: LARGEUR_VIGNETTE, height: HAUTEUR_DIAPO * ECHELLE_VIGNETTE }}
    >
      <div
        className="pointer-events-none origin-top-left"
        style={{ transform: `scale(${ECHELLE_VIGNETTE})` }}
        inert
      >
        <Diapositive diapositive={diapositive} contexte={contexte} variables={variables} statique />
      </div>
    </button>
  );
});
