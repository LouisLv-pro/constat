// Pièces communes aux diapositives : mode de rendu, texte coupé, cadre de graphique.

import {
  createContext,
  use,
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactElement,
  type ReactNode,
} from "react";
import { cn } from "../classes";
import { libelleCategorie } from "../format";
import { ChartContainer, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { Infobulle } from "@/components/Infobulle";

/**
 * `statique` : pellicule et export. Graphiques à taille fixe en pixels, sans `ResponsiveContainer`,
 * sans infobulle ni animation.
 */
export const RenduStatique = createContext(false);

export function useStatique(): boolean {
  return use(RenduStatique);
}

/**
 * Édition au clic (specs 55 et 89) : fournie par le diaporama pour la diapositive affichée
 * seulement, jamais en plein écran, dans la pellicule ni à l'export. Un texte dont le chemin est
 * dans `editables` (les chemins de `lire_textes`) devient éditable en place au clic ; sa saisie
 * validée remonte par `onTexte`. `onMiseEnAvant` : un clic sur une barre ou une part.
 * `saisieRefusee` : la dernière saisie refusée par le serveur ; son champ reste ouvert sur elle
 * jusqu'à une nouvelle saisie, ou `onAbandon` (Échap, ou fermeture sans retouche). `onSaisie` : un
 * texte est retouché dans son champ, pas encore validé.
 */
export interface EditionTextes {
  editables: ReadonlySet<string>;
  onTexte: (chemin: string, texte: string) => void;
  onMiseEnAvant?: (cheminGraphique: string, categorie: string) => void;
  saisieRefusee?: { chemin: string; saisie: string } | null;
  onAbandon?: () => void;
  onSaisie?: (enCours: boolean) => void;
}

export const ContexteEdition = createContext<EditionTextes | null>(null);

const LIGNES = {
  1: "line-clamp-1",
  2: "line-clamp-2",
  3: "line-clamp-3",
  4: "line-clamp-4",
  6: "line-clamp-6",
  14: "line-clamp-14",
} as const;

/**
 * Texte coupé à `lignes` lignes ; son intégralité au survol (attribut `title`, sans script).
 * `chemin` : chemin du texte dans la demande ; en édition, un texte modifiable devient un champ
 * en place (spec 89) : Entrée ou la perte du focus valide, Maj+Entrée va à la ligne, Échap annule.
 */
export function TexteCoupe({
  texte,
  lignes,
  className,
  as: Balise = "p",
  chemin = null,
}: {
  texte: string;
  lignes: keyof typeof LIGNES;
  className?: string;
  as?: "p" | "h1" | "h2" | "h3" | "span" | "div";
  chemin?: string | null;
}) {
  const edition = use(ContexteEdition);
  const [ouvert, setOuvert] = useState(false);
  // Après Entrée ou Échap, le focus revient sur le texte (sinon il tombe sur `body` et les
  // flèches ne naviguent plus) ; pas après un clic ailleurs.
  const rendreFocus = useRef(false);
  // Un retour à la ligne saisi (Maj+Entrée) se voit, sauf sur une seule ligne : il cacherait la suite.
  const classes = cn(LIGNES[lignes], "break-words", lignes > 1 && "whitespace-pre-line", className);
  if (!edition || chemin === null || !edition.editables.has(chemin)) {
    return (
      <Balise className={classes} title={texte}>
        {texte}
      </Balise>
    );
  }
  // Une saisie refusée rouvre son champ sur elle : le texte tapé n'est pas perdu.
  const refusee = edition.saisieRefusee?.chemin === chemin ? edition.saisieRefusee.saisie : null;
  if (refusee !== null) {
    return (
      <ChampEnPlace
        texte={refusee}
        invalide
        className={className}
        onFermer={(saisie, parClavier) => {
          rendreFocus.current = parClavier;
          setOuvert(false);
          if (saisie === null || saisie === refusee || saisie === texte) edition.onAbandon?.();
          else edition.onTexte(chemin, saisie);
        }}
      />
    );
  }
  if (ouvert) {
    return (
      <ChampEnPlace
        texte={texte}
        className={className}
        onFermer={(saisie, parClavier) => {
          rendreFocus.current = parClavier;
          setOuvert(false);
          if (saisie !== null && saisie !== texte) edition.onTexte(chemin, saisie);
        }}
      />
    );
  }
  const ouvrir = () => setOuvert(true);
  // Spec 68 : en édition, le texte entier passe par une infobulle (le nom accessible le contient).
  return (
    <Infobulle libelle={texte} annoncee={false}>
      <Balise
        className={cn(
          classes,
          "cursor-text rounded-xs outline-offset-4 outline-ring hover:outline-3 hover:outline-dashed focus-visible:outline-4",
        )}
        ref={(element: HTMLElement | null) => {
          if (!element || !rendreFocus.current) return;
          rendreFocus.current = false;
          element.focus();
        }}
        role="button"
        tabIndex={0}
        aria-label={`Modifier : ${texte}`}
        onClick={ouvrir}
        onKeyDown={(evenement) => {
          if (evenement.key !== "Enter" && evenement.key !== " ") return;
          evenement.preventDefault();
          evenement.stopPropagation();
          ouvrir();
        }}
      >
        {texte}
      </Balise>
    </Infobulle>
  );
}

/**
 * Champ d'un texte modifié en place : la typographie du texte (`className`), sa hauteur suit la
 * saisie. `onFermer(saisie)` une seule fois : la saisie à la validation, `null` à l'annulation
 * (la perte du focus qui suit la fermeture ne valide pas une seconde fois) ; `parClavier` : par
 * Entrée ou Échap. `invalide` : la saisie a été refusée (message dans le panneau d'édition).
 */
function ChampEnPlace({
  texte,
  className,
  invalide = false,
  onFermer,
}: {
  texte: string;
  className?: string;
  invalide?: boolean;
  onFermer: (saisie: string | null, parClavier: boolean) => void;
}) {
  const [saisie, setSaisie] = useState(texte);
  const onSaisie = use(ContexteEdition)?.onSaisie;
  useEffect(() => () => onSaisie?.(false), [onSaisie]);
  const termine = useRef(false);
  const fermer = (valeur: string | null, parClavier = false) => {
    if (termine.current) return;
    termine.current = true;
    onFermer(valeur, parClavier);
  };
  return (
    <textarea
      // Le champ remplace le texte cliqué : il doit recevoir le curseur tout de suite.
      autoFocus
      value={saisie}
      rows={1}
      aria-label="Texte modifié"
      aria-invalid={invalide || undefined}
      onFocus={(evenement) => {
        const fin = evenement.currentTarget.value.length;
        evenement.currentTarget.setSelectionRange(fin, fin);
      }}
      onChange={(evenement) => {
        setSaisie(evenement.target.value);
        onSaisie?.(evenement.target.value !== texte);
      }}
      onKeyDown={(evenement) => {
        if (evenement.key === "Enter" && !evenement.shiftKey) {
          evenement.preventDefault();
          evenement.stopPropagation();
          fermer(saisie, true);
        } else if (evenement.key === "Escape") {
          evenement.preventDefault();
          evenement.stopPropagation();
          fermer(null, true);
        }
      }}
      onBlur={() => fermer(saisie)}
      className={cn(
        className,
        "block w-full resize-none field-sizing-content overflow-hidden rounded-xs bg-transparent break-words outline-3 outline-offset-4",
        invalide ? "outline-error-deep" : "outline-ring",
      )}
    />
  );
}

export type Dimensions = { width?: number; height?: number };

/**
 * Cadre d'un graphique Recharts de taille fixe. À l'écran : le `ChartContainer` de shadcn
 * (infobulles), qui mesure une boîte déjà fixe. En statique : le graphique seul, à taille donnée.
 */
export function CadreGraphique({
  largeur,
  hauteur,
  config,
  children,
}: {
  largeur: number;
  hauteur: number;
  config: ChartConfig;
  children: (dimensions: Dimensions) => ReactElement;
}) {
  const statique = useStatique();
  const style: CSSProperties = { width: largeur, height: hauteur };
  if (statique) {
    return (
      <div data-slot="chart" className="text-slide-axis" style={style}>
        {children({ width: largeur, height: hauteur })}
      </div>
    );
  }
  return (
    <ChartContainer
      config={config}
      className="aspect-auto text-slide-axis"
      style={style}
      initialDimension={{ width: largeur, height: hauteur }}
    >
      {children({})}
    </ChartContainer>
  );
}

/** Contenu d'infobulle : libellé de série et valeur formatée en français. */
export function contenuInfobulle(
  formater: (valeur: number | null, cle: string) => string,
  /**
   * Spec 113 : en-tête sur un axe numérique, depuis la valeur `x` de la ligne survolée (le composant
   * shadcn ne transmet qu'un libellé de texte). Sans lui : la période ou la catégorie.
   */
  enteteAxe?: (x: number | null) => string,
): ReactElement {
  return (
    <ChartTooltipContent
      className="min-w-40 text-body-sm"
      labelFormatter={(libelle, contenu) => {
        if (!enteteAxe) return libelleCategorie(String(libelle ?? ""));
        const x: unknown = (contenu[0]?.payload as { x?: unknown } | undefined)?.x;
        return enteteAxe(typeof x === "number" ? x : null);
      }}
      formatter={(valeur, _nom, item) => (
        <div className="flex w-full items-center justify-between gap-4">
          <span className="flex items-center gap-1.5 text-muted-foreground">
            <span className="size-2.5 shrink-0 rounded-xs" style={{ background: item.color }} />
            {itemLibelle(item)}
          </span>
          <span className="font-medium text-foreground tabular-nums">
            {formater(typeof valeur === "number" ? valeur : null, String(item.dataKey ?? ""))}
          </span>
        </div>
      )}
    />
  );
}

function itemLibelle(item: { name?: unknown }): ReactNode {
  return typeof item.name === "string" || typeof item.name === "number" ? item.name : null;
}

/**
 * Pastille et nom d'une série, pour la légende au-dessus d'un graphique. Toujours sur une ligne :
 * avec beaucoup de séries ou peu de place, les noms se coupent (entiers au survol).
 */
export function Legende({ series }: { series: { nom: string; couleur: string }[] }) {
  return (
    <ul className="flex min-w-0 shrink justify-end gap-x-4 overflow-hidden text-slide-axis text-body">
      {series.map((s, i) => (
        <li key={`${i}-${s.nom}`} className="flex min-w-0 shrink items-center gap-2">
          <span className="size-3 shrink-0 rounded-xs" style={{ background: s.couleur }} />
          <span className="min-w-0 truncate" title={s.nom}>
            {s.nom}
          </span>
        </li>
      ))}
    </ul>
  );
}
