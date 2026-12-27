// Spec 09, « Saisie » : touches de la zone de saisie multiligne, fonctions pures.

export const LIGNES_MAX = 8;

export interface ToucheSaisie {
  key: string;
  shiftKey: boolean;
  isComposing?: boolean;
}

export interface ContexteSaisie {
  /** Une liste de complétion (`/` ou `@`) est ouverte. */
  listeOuverte: boolean;
  valeur: string;
  /** Dernier message envoyé du fil, ou `null`. */
  dernierEnvoye: string | null;
  /** Spec 91 : des pièces sont jointes, le message peut partir sans texte. */
  aPieces?: boolean;
}

export type ActionSaisie = "envoyer" | "saut-de-ligne" | "choisir-option" | "rappeler" | "aucune";

/** Ce que la zone fait d'une touche. « aucune » : le navigateur fait son travail habituel. */
export function actionTouche(touche: ToucheSaisie, contexte: ContexteSaisie): ActionSaisie {
  if (touche.isComposing) return "aucune";
  if (touche.key === "Enter") {
    if (contexte.listeOuverte) return "choisir-option";
    if (touche.shiftKey) return "saut-de-ligne";
    return contexte.valeur.trim() === "" && !contexte.aPieces ? "aucune" : "envoyer";
  }
  if (
    touche.key === "ArrowUp" &&
    !contexte.listeOuverte &&
    contexte.valeur === "" &&
    contexte.dernierEnvoye !== null
  ) {
    return "rappeler";
  }
  return "aucune";
}

/**
 * Spec 61 : bouton rond « Envoyer ». Actif si le champ a du texte et que la saisie n'est pas
 * bloquée, y compris pendant un tour (file de messages, spec 09).
 */
export function boutonEnvoyer({
  valeur,
  saisieBloquee,
  aPieces = false,
}: {
  valeur: string;
  saisieBloquee: boolean;
  tourEnCours: boolean;
  aPieces?: boolean;
}): { nomAccessible: string; actif: boolean } {
  return { nomAccessible: "Envoyer", actif: (valeur.trim() !== "" || aPieces) && !saisieBloquee };
}

/**
 * Hauteur de la zone en lignes : une par retour à la ligne, de `min` à `max`. Repli des navigateurs
 * sans `field-sizing`, qui compte, lui, les lignes affichées.
 */
export function lignesSaisie(texte: string, min = 1, max = LIGNES_MAX): number {
  const lignes = texte.split("\n").length;
  return Math.min(Math.max(lignes, min), max);
}
