// Étiquettes SVG des graphiques : libellés d'axe coupés (entiers au survol par `<title>`) et
// valeurs directes en bout de barre. Les textes portent les jetons de texte, jamais la couleur
// de la série.

import type { CSSProperties, ReactElement, ReactNode } from "react";
import type { LabelProps } from "recharts";
import { cn } from "../classes";
import { formaterNombre, libelleCategorie } from "../format";
import { deuxLignes, tronquer } from "../graphiques";

// Couleur des graduations en style en ligne : le `ChartContainer` de shadcn colore tout texte
// de graduation par une règle plus spécifique qu'une classe `fill-*`. Spec 87 : graduations et
// catégories en `slide-axis` (16 px), donc en `body`, jamais en `mute`.
const ENCRE: CSSProperties = { fill: "var(--color-ink)" };
const CORPS: CSSProperties = { fill: "var(--color-body)" };

interface TickProps {
  x: number | string;
  y: number | string;
  payload: { value: unknown };
}

/** Libellé d'une catégorie sur l'axe vertical (barres horizontales), coupé à `maxCar`. */
export function tickCategorieVertical(
  maxCar: number,
  miseEnAvant: string | null,
  /** Libellé d'une clé d'axe synthétique (cascade : les clés sont uniques, pas les libellés). */
  libelle: (cle: string) => string = (cle) => cle,
) {
  return function Tick({ x, y, payload }: TickProps): ReactNode {
    const brut = String(payload.value ?? "");
    const texte = libelleCategorie(libelle(brut));
    const cite = miseEnAvant !== null && brut === miseEnAvant;
    return (
      <text
        x={Number(x) - 4}
        y={Number(y)}
        dy="0.35em"
        textAnchor="end"
        className={cn("text-slide-axis", cite && "font-semibold")}
        style={cite ? ENCRE : CORPS}
      >
        <title>{texte}</title>
        {tronquer(texte, maxCar)}
      </text>
    );
  };
}

/** Libellé d'une catégorie sous l'axe horizontal (colonnes, courbes), coupé à `maxCar`. */
export function tickCategorieHorizontal(maxCar: number, miseEnAvant: string | null) {
  return function Tick({ x, y, payload }: TickProps): ReactNode {
    const brut = String(payload.value ?? "");
    const texte = libelleCategorie(brut);
    const cite = miseEnAvant !== null && brut === miseEnAvant;
    return (
      <text
        x={Number(x)}
        y={Number(y) + 10}
        dy="0.71em"
        textAnchor="middle"
        className={cn("text-slide-axis", cite && "font-semibold")}
        style={cite ? ENCRE : CORPS}
      >
        <title>{texte}</title>
        {tronquer(texte, maxCar)}
      </text>
    );
  };
}

/** Spec 113 : graduation d'un axe horizontal de nombres, sous l'axe. */
export function tickNombreHorizontal({ x, y, payload }: TickProps): ReactNode {
  return (
    <text
      x={Number(x)}
      y={Number(y) + 10}
      dy="0.71em"
      textAnchor="middle"
      className="text-slide-axis tabular-nums"
      style={CORPS}
    >
      {formaterNombre(Number(payload.value), { compactDes: 1000 })}
    </text>
  );
}

/** Boîte qu'un trait donne à son étiquette (Recharts). */
interface Boite {
  viewBox?: { x?: number; y?: number; width?: number; height?: number };
}

/** Spec 113 : nom d'un axe horizontal de nombres, sous ses graduations, à droite. */
export function nomAxeHorizontal(texte: string) {
  return function Nom({ viewBox }: Boite): ReactElement {
    const { x = 0, y = 0, width = 0, height = 0 } = viewBox ?? {};
    return (
      <text
        x={x + width}
        y={y + height - 4}
        textAnchor="end"
        className="text-slide-axis"
        style={CORPS}
      >
        {texte}
      </text>
    );
  };
}

/**
 * Spec 113 : étiquette d'un repère horizontal (au-dessus du trait, à gauche) ou d'une diagonale
 * (au-dessus du trait, vers son extrémité).
 */
export function etiquetteTrait(texte: string, diagonale = false) {
  return function Etiquette({ viewBox }: Boite): ReactElement {
    const { x = 0, y = 0, width = 0, height = 0 } = viewBox ?? {};
    return (
      <text
        x={diagonale ? x + width * 0.86 : x + 8}
        y={diagonale ? y + height * 0.14 - 10 : y - 6}
        textAnchor={diagonale ? "end" : "start"}
        className="text-slide-axis"
        style={CORPS}
      >
        {texte}
      </text>
    );
  };
}

/**
 * Libellé d'une colonne sur deux lignes au plus (cascade) ; la clé de l'axe est synthétique,
 * `libelle` donne le texte. Entier au survol.
 */
export function tickCategorieDeuxLignes(maxCar: number, libelle: (cle: string) => string) {
  return function Tick({ x, y, payload }: TickProps): ReactNode {
    const texte = libelleCategorie(libelle(String(payload.value ?? "")));
    return (
      <text
        x={Number(x)}
        y={Number(y) + 10}
        textAnchor="middle"
        className="text-slide-axis"
        style={CORPS}
      >
        <title>{texte}</title>
        {deuxLignes(texte, maxCar).map((ligne, i) => (
          <tspan key={i} x={Number(x)} dy={i === 0 ? "0.71em" : "1.25em"}>
            {ligne}
          </tspan>
        ))}
      </text>
    );
  };
}

/**
 * Graduation de l'axe des valeurs : nombre formaté, discret. Recharts donne déjà `x` à 8 px du
 * bord droit de l'axe (taille de graduation et marge par défaut) : ne pas décaler une seconde
 * fois, sinon le texte déborde de l'axe à gauche et le cadre du graphique le rogne.
 */
export function tickValeur(
  formater: (valeur: number) => string,
  {
    ancre = "end",
    couleur,
  }: {
    /** `start` pour un axe à droite : Recharts y place `x` à 8 px de son bord gauche. */
    ancre?: "start" | "end";
    /** Couleur de la série que l'axe mesure (graphique à deux axes) ; sinon le ton discret. */
    couleur?: string;
  } = {},
) {
  const style: CSSProperties = couleur ? { fill: couleur } : CORPS;
  return function Tick({ x, y, payload }: TickProps): ReactNode {
    const valeur = Number(payload.value);
    return (
      <text
        x={Number(x)}
        y={Number(y)}
        dy="0.35em"
        textAnchor={ancre}
        className={cn("text-slide-axis tabular-nums", couleur && "font-medium")}
        style={style}
      >
        {Number.isFinite(valeur) ? formater(valeur) : ""}
      </text>
    );
  };
}

/**
 * Valeur en bout de barre horizontale, du côté où la barre finit (à droite si positive, à gauche
 * si négative). `citee(index)` met la valeur en gras.
 */
export function etiquetteFinDeBarre(
  formater: (valeur: number | null) => string,
  citee: (index: number) => boolean = () => false,
  etiquette?: (index: number) => string | null,
) {
  return function Etiquette(props: LabelProps): ReactElement {
    const x = Number(props.x ?? 0);
    const largeur = Number(props.width ?? 0);
    const y = Number(props.y ?? 0) + Number(props.height ?? 0) / 2;
    const valeur = typeof props.value === "number" ? props.value : null;
    // Barre vide (valeur absente) : aucune étiquette.
    if (valeur === null) return <g />;
    const negative = valeur < 0;
    const fin = negative ? Math.min(x, x + largeur) : Math.max(x, x + largeur);
    const index = props.index ?? -1;
    const suffixe = etiquette ? etiquette(index) : null;
    return (
      <text
        x={negative ? fin - 8 : fin + 8}
        y={y}
        dy="0.35em"
        textAnchor={negative ? "end" : "start"}
        className={cn(
          "text-slide-value tabular-nums",
          citee(index) ? "fill-ink font-semibold" : "fill-body",
        )}
      >
        {suffixe ? `${formater(valeur)} (${suffixe})` : formater(valeur)}
      </text>
    );
  };
}

/**
 * Spec 87 : valeur écrite au bout d'une colonne (au-dessus si positive, dessous si négative).
 * Empilées : `total(index)` donne le total de la pile, écrit au-dessus de son dernier segment
 * (les autres segments n'écrivent rien).
 */
export function etiquetteHautDeColonne(
  formater: (valeur: number) => string,
  total?: (index: number) => number | null,
) {
  return function Etiquette(props: LabelProps): ReactElement {
    const brute = typeof props.value === "number" ? props.value : null;
    const valeur = total ? total(props.index ?? -1) : brute;
    if (valeur === null || brute === null) return <g />;
    const x = Number(props.x ?? 0) + Number(props.width ?? 0) / 2;
    const y = Number(props.y ?? 0);
    const hauteur = Number(props.height ?? 0);
    const haut = Math.min(y, y + hauteur);
    const bas = Math.max(y, y + hauteur);
    const negative = valeur < 0;
    return (
      <text
        x={x}
        y={negative ? bas + 6 : haut - 6}
        dy={negative ? "0.71em" : 0}
        textAnchor="middle"
        className="fill-body text-slide-value tabular-nums"
      >
        {formater(valeur)}
      </text>
    );
  };
}
