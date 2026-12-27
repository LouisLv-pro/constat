// Géométrie d'une diapositive : mise en page à taille logique fixe (1280 × 720 px), agrandie
// ou réduite par `transform: scale()` dans la visionneuse. Les zones des graphiques ont des
// tailles fixes : l'écran, la pellicule et l'export dessinent le même graphique.

import type { Disposition } from "./types";

export const LARGEUR_DIAPO = 1280;
export const HAUTEUR_DIAPO = 720;

/**
 * Marges et hauteurs d'une diapositive de contenu, en pixels logiques (spec 87 : échelle de 4,
 * marges latérales de 64 px). L'en-tête tient le titre sur deux lignes de 48 px (96 px) et, s'il
 * y en a un, le sous-titre dessous (128 px). Le repère « Point clé » ou « Annexe » est posé dans la
 * marge haute, au-dessus de l'en-tête (`repereHaut`, `repere`).
 */
export const GEOMETRIE = {
  margeX: 64,
  margeHaut: 48,
  margeBas: 32,
  repereHaut: 16,
  repere: 24,
  entete: 96,
  enteteSousTitre: 128,
  ecartEntete: 24,
  pied: 20,
  ecartPied: 24,
  colonneCommentaire: 336,
  ecartColonnes: 48,
  bandeCommentaire: 60,
  // 476 - 60 - 20 = 396 px : la zone du graphique garde 55 % de la diapositive sous un commentaire.
  ecartBande: 20,
  bandeCommentaireCourte: 32,
  ecartBandeCourt: 16,
  legende: 24,
  ecartLegende: 12,
} as const;

const G = GEOMETRIE;

/** Largeur utile entre les marges. */
export const LARGEUR_UTILE = LARGEUR_DIAPO - 2 * G.margeX;

/** Hauteur du corps d'une diapositive de contenu sans sous-titre, sous l'en-tête et au-dessus du pied. */
export const HAUTEUR_CORPS =
  HAUTEUR_DIAPO - G.margeHaut - G.margeBas - G.entete - G.ecartEntete - G.ecartPied - G.pied;

/** Hauteur de l'en-tête : la présence du sous-titre est une donnée de la diapositive. */
export function hauteurEntete(avecSousTitre: boolean): number {
  return avecSousTitre ? G.enteteSousTitre : G.entete;
}

/** Hauteur du corps : ce que l'en-tête ne prend pas. */
export function hauteurCorps(avecSousTitre: boolean): number {
  return HAUTEUR_CORPS - (hauteurEntete(avecSousTitre) - G.entete);
}

/**
 * Spec 93 : page A4 d'un compte rendu, en pixels logiques. Mêmes valeurs que `compte_rendu.py`, qui
 * calcule la taille de chaque bloc (un test Python compare les deux). `impression` : 210 mm sur
 * 1240 px, à 96 px par pouce.
 */
export const PAGE = {
  largeur: 1240,
  hauteur: 1754,
  margeCote: 80,
  margeHaut: 72,
  basDePage: 96,
  ecartRangees: 28,
  ecartColonnes: 40,
  ecart: 16,
  ecartTitre: 4,
  ecartPoints: 8,
  colonne: 304,
  impression: 0.64008,
} as const;

export type PlaceCommentaire = "cote" | "bas" | null;

export interface ZonesPreuve {
  /** Taille de chaque zone de graphique (légende comprise). */
  largeur: number;
  hauteur: number;
  /** Taille du dessin lui-même, sous la ligne de légende. */
  hauteurDessin: number;
  commentaire: PlaceCommentaire;
}

/**
 * Zones d'une preuve : un graphique avec son commentaire en colonne à droite, ou deux graphiques
 * côte à côte avec le commentaire en bande dessous.
 */
export function zonesPreuve(
  nombreGraphiques: number,
  avecCommentaire: boolean,
  avecSousTitre = false,
): ZonesPreuve {
  const corps = hauteurCorps(avecSousTitre);
  const deux = nombreGraphiques >= 2;
  const commentaire: PlaceCommentaire = avecCommentaire ? (deux ? "bas" : "cote") : null;
  const largeurGraphiques =
    commentaire === "cote" ? LARGEUR_UTILE - G.colonneCommentaire - G.ecartColonnes : LARGEUR_UTILE;
  const largeur = deux ? (largeurGraphiques - G.ecartColonnes) / 2 : largeurGraphiques;
  const bande = bandeBas(avecSousTitre);
  const hauteur = commentaire === "bas" ? corps - bande.hauteur - bande.ecart : corps;
  return { largeur, hauteur, hauteurDessin: hauteur - G.legende - G.ecartLegende, commentaire };
}

/**
 * Bande du commentaire sous les graphiques : deux lignes, ou une seule avec un sous-titre, pour
 * que la zone du graphique garde 396 px (55 % de la diapositive) : 444 - 32 - 16 = 396.
 */
export function bandeBas(avecSousTitre: boolean): {
  hauteur: number;
  ecart: number;
  lignes: 1 | 2;
} {
  return avecSousTitre
    ? { hauteur: G.bandeCommentaireCourte, ecart: G.ecartBandeCourt, lignes: 1 }
    : { hauteur: G.bandeCommentaire, ecart: G.ecartBande, lignes: 2 };
}

export interface ZonesDisposition {
  colonnes?: number;
  largeurEncadre?: number;
  hauteurEncadre?: number;
  ecart?: number;
  largeurFigure?: number;
  hauteurFigure?: number;
  largeurGraphique?: number;
  largeurGraphiqueCommentaire?: number;
  hauteurGraphique?: number;
  hauteurGraphiqueCommentaire?: number;
  largeurCommentaire?: number;
  largeurEncadres?: number;
  commentaire?: PlaceCommentaire;
  largeurAction?: number;
  largeurLevier?: number;
  hauteurLigne?: number;
}

/**
 * Spec 78 : zones par `disposition` (table de constantes, aucune règle ici : la disposition
 * vient de Python). Chaque entrée donne les largeurs/hauteurs logiques des blocs d'une
 * diapositive de contenu.
 */
export const ZONES_PAR_DISPOSITION: Record<Disposition, ZonesDisposition> = {
  rangee: { colonnes: 4, largeurEncadre: 264, hauteurEncadre: 136, ecart: G.ecartColonnes },
  heros: { largeurFigure: LARGEUR_UTILE, hauteurFigure: HAUTEUR_CORPS },
  graphique: {
    largeurGraphique: LARGEUR_UTILE,
    hauteurGraphique: HAUTEUR_CORPS,
    commentaire: null,
  },
  graphique_commentaire: {
    largeurGraphique: LARGEUR_UTILE - G.colonneCommentaire - G.ecartColonnes,
    largeurCommentaire: G.colonneCommentaire,
    hauteurGraphique: HAUTEUR_CORPS,
    commentaire: "cote",
  },
  graphique_encadres: {
    largeurGraphique: LARGEUR_UTILE - 304 - G.ecartColonnes,
    largeurGraphiqueCommentaire: LARGEUR_UTILE - 304 - G.colonneCommentaire - 2 * G.ecartColonnes,
    largeurEncadres: 304,
    largeurCommentaire: G.colonneCommentaire,
    hauteurGraphique: HAUTEUR_CORPS,
    commentaire: "cote",
  },
  deux_graphiques: {
    largeurGraphique: (LARGEUR_UTILE - G.ecartColonnes) / 2,
    largeurCommentaire: LARGEUR_UTILE,
    hauteurGraphique: HAUTEUR_CORPS,
    hauteurGraphiqueCommentaire: HAUTEUR_CORPS - G.bandeCommentaire - G.ecartBande,
    commentaire: "bas",
  },
  pleine_largeur: {
    largeurGraphique: LARGEUR_UTILE,
    largeurCommentaire: LARGEUR_UTILE,
    hauteurGraphique: HAUTEUR_CORPS,
    hauteurGraphiqueCommentaire: HAUTEUR_CORPS - G.bandeCommentaire - G.ecartBande,
    commentaire: "bas",
  },
  actions_leviers: { largeurAction: 752, largeurLevier: 360, hauteurLigne: 88 },
};

/** Facteur d'échelle pour faire tenir la diapositive dans un conteneur, sans la déformer. */
export function echelle(largeurConteneur: number, hauteurConteneur: number): number {
  if (!(largeurConteneur > 0) || !(hauteurConteneur > 0)) return 0;
  return Math.min(largeurConteneur / LARGEUR_DIAPO, hauteurConteneur / HAUTEUR_DIAPO);
}

/**
 * Hauteurs d'un tableau dans une diapositive (textes de 16 px, `slide-axis`). L'en-tête tient
 * deux lignes : un libellé décidé par Python (« Évolution du CA (%) ») se lit en entier.
 */
export const TABLEAU = { entete: 56, ligne: 36, note: 32 } as const;

/**
 * Lignes d'un tableau qui tiennent dans `hauteur` ; si toutes ne tiennent pas, une ligne de note
 * dit combien restent (celles coupées ici et les `restantes` coupées par Python).
 */
export function coupeTableau(
  nombreLignes: number,
  restantes: number,
  hauteur: number,
): { visibles: number; nonAffichees: number } {
  const place = Math.max(0, hauteur - TABLEAU.entete);
  const toutes = Math.floor(place / TABLEAU.ligne);
  if (nombreLignes <= toutes && restantes === 0) return { visibles: nombreLignes, nonAffichees: 0 };
  const visibles = Math.min(
    nombreLignes,
    Math.max(0, Math.floor((place - TABLEAU.note) / TABLEAU.ligne)),
  );
  return { visibles, nonAffichees: nombreLignes - visibles + Math.max(0, restantes) };
}
