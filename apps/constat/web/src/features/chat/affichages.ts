// Spec 109 : géométrie d'un affichage de la conversation, reprise par les tableaux de bord
// (spec 112). Fonctions pures.

import type { Composition, Graphique } from "@/features/visionneuse/types";

/**
 * Échelle fixe du dessin : les 16 px des axes d'un support font ici environ 12 px. La largeur
 * logique suit la colonne, jamais l'échelle : un texte ne rapetisse pas.
 */
export const ECHELLE_AFFICHAGE = 0.77;

/** Hauteurs logiques, avant l'échelle. */
const HAUTEUR_GRAPHIQUE = 340;
const HAUTEURS: Partial<Record<Composition, number>> = {
  // Le chiffre (112 px) et deux lignes de libellé.
  chiffre_cle: 190,
  rangee_kpi: 130,
  kpi_tendance: 300,
};

/**
 * Formes qui empilent une rangée par catégorie : à partir de treize, la carte s'allonge pour que les
 * étiquettes (16 px) ne se chevauchent pas. `autour` : la ligne de tête, et la légende d'une carte
 * de chaleur. `auPlus` : une case ne grandit pas au-delà, la carte se raccourcit alors avec elles.
 */
const RANGEE = 24;
const RANGEES: Partial<Record<Composition, { autour: number; auPlus?: number }>> = {
  barres: { autour: 36 },
  barres_classees: { autour: 36 },
  contributions: { autour: 36 },
  realise_objectif: { autour: 36 },
  carte_chaleur: { autour: 108, auPlus: 48 },
  // Ligne de tête, étiquette du repère et graduations.
  intervalles: { autour: 92, auPlus: 48 },
};

/** Largeur logique sous laquelle une forme n'est plus lisible : son cadre défile alors de côté. */
const LARGEURS_MIN: Partial<Record<Composition, number>> = {
  anneau: 680,
  barres_groupees: 520,
  carte_chaleur: 520,
  intervalles: 640,
  pente: 520,
  petits_multiples: 520,
  realise_objectif: 520,
};
const LARGEUR_MIN_TUILE = 190;

/** Cadre de `TableauAnalyse` sans repli : bordures et en-tête, une ligne, hauteur au plus. */
const TABLEAU = { entete: 30, ligne: 33, maximum: 288 } as const;

/**
 * Hauteur logique dans un cadre de `disponible` pixels logiques : le cadre, sauf pour les formes qui
 * empilent des rangées. `lignes` : ces rangées (barres, rangées d'une carte de chaleur).
 */
export function hauteurDansCadre(
  forme: Composition,
  lignes: number,
  disponible: number,
  /** Hauteur d'une rangée, quand le cadre en permet plus que la conversation. */
  rangeeAuPlus?: number,
): number {
  const rangees = RANGEES[forme];
  if (!rangees) return disponible;
  const { autour } = rangees;
  const auPlus = rangees.auPlus === undefined ? Infinity : (rangeeAuPlus ?? rangees.auPlus);
  const courte = Math.min(disponible, autour + auPlus * Math.max(1, lignes));
  return Math.max(courte, autour + RANGEE * lignes);
}

export function hauteurLogique(forme: Composition, lignes: number): number {
  return hauteurDansCadre(forme, lignes, HAUTEURS[forme] ?? HAUTEUR_GRAPHIQUE);
}

/** Les lignes qu'un affichage lu empile ; l'état du fil en donne le nombre avant la lecture. */
export function lignesDessinees(graphique: Graphique): number {
  const donnees = graphique.donnees as { lignes?: unknown[]; categories?: unknown[] } | undefined;
  return donnees?.lignes?.length ?? donnees?.categories?.length ?? 0;
}

/** Largeur logique du dessin dans une colonne de `largeur` pixels à l'écran. */
export function largeurLogique(graphique: Graphique, largeur: number): number {
  const minimum =
    graphique.composition === "rangee_kpi"
      ? graphique.donnees.length * LARGEUR_MIN_TUILE
      : (LARGEURS_MIN[graphique.composition] ?? 0);
  return Math.max(Math.floor(largeur / ECHELLE_AFFICHAGE), minimum);
}

/** Hauteur à l'écran, connue avant la lecture : la conversation ne saute pas à l'arrivée. */
export function hauteurReservee(forme: Composition, lignes: number): number {
  if (forme !== "tableau") return Math.ceil(hauteurLogique(forme, lignes) * ECHELLE_AFFICHAGE);
  return Math.min(TABLEAU.maximum, TABLEAU.entete + TABLEAU.ligne * lignes);
}
