// Spec 112 : pixels d'un tableau de bord. L'agent place chaque vignette sur douze colonnes ; ici,
// seulement la hauteur d'une ligne, le repli d'un panneau étroit et la hauteur lisible d'une forme.
// Fonctions pures.

import {
  ECHELLE_AFFICHAGE,
  hauteurDansCadre,
  largeurLogique,
  lignesDessinees,
} from "@/features/chat/affichages";
import { formaterNombre, optionsFormat } from "@/features/visionneuse/format";
import type { Composition, Graphique } from "@/features/visionneuse/types";
import type { VignetteLue } from "@/lib/projets";

/** Une ligne : la hauteur d'un chiffre clé. Elle grandit si son contenu le demande. */
export const HAUTEUR_LIGNE = 120;

/** Largeurs de la grille (pas de la fenêtre) à partir desquelles elle a douze, puis deux colonnes. */
const LARGEUR_DOUZE = 960;
const LARGEUR_DEUX = 560;

export type Colonnes = 12 | 2 | 1;

export function colonnesPour(largeur: number): Colonnes {
  if (largeur >= LARGEUR_DOUZE) return 12;
  return largeur >= LARGEUR_DEUX ? 2 : 1;
}

export interface VignettePlacee {
  vignette: VignetteLue;
  gridColumn: string;
  gridRow: string;
}

/**
 * De haut en bas, puis de gauche à droite dans une bande (des lignes que relie une vignette haute) :
 * une colonne de chiffres à côté d'un grand graphique se lit d'un bloc.
 */
function ordreDeLecture(vignettes: readonly VignetteLue[]): VignetteLue[] {
  const bandes: VignetteLue[][] = [];
  let fin = 0;
  for (const vignette of [...vignettes].sort((a, b) => a.place.ligne - b.place.ligne)) {
    const { ligne, hauteur } = vignette.place;
    if (ligne >= fin) bandes.push([]);
    bandes.at(-1)?.push(vignette);
    fin = Math.max(fin, ligne + hauteur);
  }
  return bandes.flatMap((bande) =>
    bande.sort((a, b) => a.place.colonne - b.place.colonne || a.place.ligne - b.place.ligne),
  );
}

/**
 * Les vignettes dans l'ordre de lecture, avec leur place. Sur douze colonnes, celle de l'agent. Sur
 * deux, deux chiffres qui se suivent partagent une rangée ; un graphique, qui n'y serait plus
 * lisible, et un chiffre seul prennent toute la largeur : jamais de trou.
 */
export function disposer(vignettes: readonly VignetteLue[], colonnes: Colonnes): VignettePlacee[] {
  const ordre = ordreDeLecture(vignettes);
  if (colonnes === 12) {
    return ordre.map((vignette) => {
      const { colonne, ligne, largeur, hauteur } = vignette.place;
      return {
        vignette,
        gridColumn: `${colonne} / span ${largeur}`,
        gridRow: `${ligne} / span ${hauteur}`,
      };
    });
  }
  const chiffre = (v: VignetteLue | undefined) =>
    v !== undefined && v.place.hauteur === 1 && v.place.largeur <= 6;
  let aGauche = false;
  return ordre.map((vignette, i) => {
    const aDroite = aGauche;
    aGauche = colonnes === 2 && !aDroite && chiffre(vignette) && chiffre(ordre[i + 1]);
    return {
      vignette,
      gridColumn: `span ${aGauche || aDroite ? 1 : colonnes}`,
      gridRow: `span ${vignette.place.hauteur}`,
    };
  });
}

/** Réduction au plus d'un dessin plus large que sa vignette : ses axes font alors 10 px environ. */
const ECHELLE_MIN = 0.6;
/**
 * Largeur logique de la légende d'un anneau (nom, valeur, part), écart compris. Une vignette d'un
 * tiers la montre en entier : c'est l'anneau qui rétrécit, jusqu'à 140 px.
 */
export const LEGENDE_ANNEAU = 380;
const LARGEUR_MIN_ANNEAU = LEGENDE_ANNEAU + 140;
/** Deux lignes croisées dans une place haute : à la taille d'un support, elles la laissent vide. */
export const HAUTEUR_CASE_MAX = 200;
/** La période et l'écart d'un indicateur, sur une ligne. */
const LARGEUR_MIN_TENDANCE = 380;

/** Tailles d'un chiffre clé (`slide-title`, `display-md`), et largeur d'un caractère de Geist. */
const CHIFFRE = 40;
const CHIFFRE_LONG = 24;
const CARACTERE = 0.6;
/** Largeur d'un caractère de l'unité, à 20 px, et son écart avec le nombre. */
const UNITE = 12;
const ECART_UNITE = 12;

function largeurChiffre(
  { donnees, encodage }: Extract<Graphique, { composition: "chiffre_cle" }>,
  taille: number,
): number {
  const nombre = formaterNombre(donnees.valeur, optionsFormat(donnees.format));
  const unite = encodage.unites[encodage.valeurs[0] ?? ""] ?? "";
  return Math.ceil(
    nombre.length * taille * CARACTERE + (unite ? ECART_UNITE + UNITE * unite.length : 0),
  );
}

/** Largeur logique sous laquelle une forme perd une partie de ce qu'elle dit. */
function largeurMinimale(graphique: Graphique): number {
  switch (graphique.composition) {
    case "anneau":
      return LARGEUR_MIN_ANNEAU;
    case "kpi_tendance":
      return LARGEUR_MIN_TENDANCE;
    case "chiffre_cle":
      return largeurChiffre(graphique, CHIFFRE_LONG);
    default:
      return largeurLogique(graphique, 0);
  }
}

/**
 * Taille logique et échelle d'un dessin dans un cadre à l'écran. Trop étroit pour la forme, le cadre
 * réduit le dessin jusqu'à `ECHELLE_MIN`, puis défile de côté (`tropLarge`). Une forme qui empile des
 * rangées ne les tasse pas : elle défile vers le bas (`tropHaut`).
 */
export function dimensionner(graphique: Graphique, cadre: { largeur: number; hauteur: number }) {
  const minimum = largeurMinimale(graphique);
  const echelle = Math.min(
    ECHELLE_AFFICHAGE,
    minimum > 0 ? Math.max(ECHELLE_MIN, cadre.largeur / minimum) : ECHELLE_AFFICHAGE,
  );
  const largeur = Math.max(minimum, Math.floor(cadre.largeur / echelle));
  const hauteur = hauteurDansCadre(
    graphique.composition,
    lignesDessinees(graphique),
    Math.floor(cadre.hauteur / echelle),
    HAUTEUR_CASE_MAX,
  );
  return {
    echelle,
    largeur,
    hauteur,
    tropLarge: largeur * echelle > cadre.largeur + 1,
    tropHaut: hauteur * echelle > cadre.hauteur + 1,
  };
}

/** Hauteur à l'écran sous laquelle une forme n'est plus lisible : sa ligne grandit alors. */
const HAUTEURS_MIN: Partial<Record<Composition, number>> = {
  chiffre_cle: 72,
  rangee_kpi: 80,
  kpi_tendance: 190,
};
const HAUTEUR_MIN_GRAPHIQUE = 220;
/** En-tête et trois lignes : au-delà, le tableau défile dans sa vignette. */
const HAUTEUR_MIN_TABLEAU = 130;

export function hauteurMinimale(forme: Composition): number {
  if (forme === "tableau") return HAUTEUR_MIN_TABLEAU;
  return HAUTEURS_MIN[forme] ?? HAUTEUR_MIN_GRAPHIQUE;
}

/**
 * Variables CSS des chiffres d'une vignette, plus petits que sur un support. Un nombre trop long pour
 * sa vignette passe à la taille en dessous : coupé, il serait faux.
 */
export function variablesChiffre(
  graphique: Graphique,
  largeur: number,
): Record<string, string> | undefined {
  if (graphique.composition === "kpi_tendance") return remplacer("figure-lg", "slide-title");
  if (graphique.composition !== "chiffre_cle") return undefined;
  const tient = largeurChiffre(graphique, CHIFFRE) <= largeur;
  return {
    ...remplacer("figure-xl", tient ? "slide-title" : "display-md"),
    ...remplacer("display-lg", "display-sm"),
    ...remplacer("slide-body", "slide-axis"),
  };
}

function remplacer(jeton: string, par: string): Record<string, string> {
  return {
    [`--text-${jeton}`]: `var(--text-${par})`,
    [`--text-${jeton}--line-height`]: `var(--text-${par}--line-height)`,
    [`--text-${jeton}--letter-spacing`]: `var(--text-${par}--letter-spacing)`,
  };
}
