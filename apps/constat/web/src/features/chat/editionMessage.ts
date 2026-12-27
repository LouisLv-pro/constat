// Spec 46, « Modifier un message et relancer » : logique pure de la saisie en mode modification.
// Le fil repart du point de reprise d'avant le message (option `forkFrom` de `submit`).

export interface EtatEdition {
  tourEnCours: boolean;
  validationEnAttente: boolean;
  filArchive: boolean;
}

export interface MessageEditable {
  id: string;
  role: "user" | "assistant" | "tool";
  texte: string;
}

export interface EditionEnCours {
  messageId: string;
  texteInitial: string;
  texteSaisie: string;
  /** Ce que la saisie contenait avant « Modifier » : rendu par « Annuler ». */
  brouillonPrecedent: string;
  bandeau: string;
  nonDefait: string;
}

export const BANDEAU_MODIFICATION = "Tu modifies un message : ce qui suit sera remplacé.";
export const NON_DEFAIT =
  "Ne sont pas défaits : les analyses et les versions de supports écrites par les tours effacés restent sur disque, et une note approuvée reste en mémoire.";

/** Indisponible pendant un tour, pendant une validation en attente et sur un fil archivé. */
export function peutModifierMessage(etat: EtatEdition): boolean {
  return !etat.tourEnCours && !etat.validationEnAttente && !etat.filArchive;
}

export function demarrerModification(
  message: MessageEditable,
  etat: EtatEdition,
  brouillonActuel = "",
): EditionEnCours | null {
  if (!peutModifierMessage(etat) || message.role !== "user") return null;
  return {
    messageId: message.id,
    texteInitial: message.texte,
    texteSaisie: message.texte,
    brouillonPrecedent: brouillonActuel,
    bandeau: BANDEAU_MODIFICATION,
    nonDefait: NON_DEFAIT,
  };
}

export function annulerModification(edition: EditionEnCours): {
  edition: null;
  texteSaisie: string;
} {
  return { edition: null, texteSaisie: edition.brouillonPrecedent };
}

/**
 * Texte à garder comme brouillon du fil, ou `null` : le texte d'une modification n'est jamais
 * gardé (il survivrait à l'envoi, à l'abandon et au changement de fil, sans son bandeau).
 */
export function brouillonAGarder(enModification: boolean, texte: string): string | null {
  return enModification ? null : texte;
}

/** Un texte pas parti, devant le brouillon tapé pendant l'attente : aucun n'efface l'autre. */
export function devantBrouillon(texte: string, brouillon: string): string {
  return brouillon === "" ? texte : `${texte}\n\n${brouillon}`;
}

/** Point de reprise du dernier tour lancé par une modification, pour « Réessayer ». */
export interface RepriseModification {
  point: string;
  tour: number;
  texte: string;
}

/**
 * « Réessayer » après un tour lancé par une modification repart du même point de reprise avec le
 * même texte (`forkFrom`) ; sinon le tour est rejoué sans message, le message étant dans le fil.
 */
export function planReessayer(
  derniere: RepriseModification | null,
): { rejouer: true } | { rejouer: false; texte: string; fork: { point: string; tour: number } } {
  if (!derniere) return { rejouer: true };
  return {
    rejouer: false,
    texte: derniere.texte,
    fork: { point: derniere.point, tour: derniere.tour },
  };
}

/** Le message et son nouveau texte, ou `null` si le texte est vide. */
export function validerModification(
  edition: EditionEnCours,
  nouveauTexte: string,
): { messageId: string; texte: string } | null {
  if (nouveauTexte.trim() === "") return null;
  return { messageId: edition.messageId, texte: nouveauTexte };
}
