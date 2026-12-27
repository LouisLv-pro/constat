// Spec 09, « File de messages » : la file est gérée par des fonctions pures (chaque fonction rend
// une nouvelle liste, jamais de modification en place). Spec 91 : les pièces suivent leur message.
// Spec 107 : le message entre dans la file avant la fin de leur dépôt, et l'attend.
import { type PieceJointe, type Puce, texteDesPuces, texteParDefaut } from "./pieces";

export const MAX_FILE = 5;

export const PHRASE_FILE_PLEINE = `La file est pleine (${MAX_FILE} messages). Attends la fin du tour ou supprime un message.`;

export interface EntreeFile {
  /** Suit le message quand la file avance : son rang, lui, change. */
  id?: string;
  texte: string;
  pieces: PieceJointe[];
  /** Pièces pas encore toutes déposées, telles qu'à l'envoi : le message attend. */
  puces?: readonly Puce[];
}

export interface EtatEnvoi {
  tourEnCours: boolean;
  file: readonly EntreeFile[];
}

export type Aiguillage =
  | { action: "envoyer" }
  | { action: "mettre-en-file"; file: EntreeFile[] }
  | { action: "refuser"; phrase: string }
  | { action: "ignorer" };

export interface EtatTour {
  tourEnCours: boolean;
  validationEnAttente: boolean;
  erreur: boolean;
  arrete: boolean;
  /** Message en cours de modification : la file l'attend, pour garder l'ordre. */
  enEdition?: string | null;
}

/** Que fait « Envoyer » : part tout de suite, entre dans la file, est refusé ou ne fait rien. */
export function aiguillerEnvoi(
  etat: EtatEnvoi,
  texte: string,
  pieces: PieceJointe[] = [],
  id?: string,
  puces?: readonly Puce[],
): Aiguillage {
  if (texte.trim() === "") return { action: "ignorer" };
  // Derrière un message qui attend son dépôt, l'ordre est gardé même entre deux tours.
  if (!etat.tourEnCours && !depotEnAttente(etat.file)) return { action: "envoyer" };
  if (etat.file.length >= MAX_FILE) return { action: "refuser", phrase: PHRASE_FILE_PLEINE };
  const entree = { id, texte, pieces, ...(puces ? { puces } : {}) };
  return { action: "mettre-en-file", file: [...etat.file, entree] };
}

export const depotEnAttente = (file: readonly EntreeFile[]) =>
  file.some((entree) => entree.puces !== undefined);

/**
 * Le dépôt d'une entrée est fini : elle porte ses pièces et peut partir. Un texte qui ne faisait que
 * nommer les fichiers les renomme ; s'il n'en reste aucun, l'entrée n'a plus rien à dire. En cours de
 * modification, elle reste, vide : `sansVides` l'ôte si l'utilisateur annule.
 */
export function finirDepot(
  file: readonly EntreeFile[],
  id: string,
  pieces: PieceJointe[],
  enEdition: string | null = null,
): EntreeFile[] {
  return file.flatMap((entree): EntreeFile[] => {
    if (entree.id !== id || !entree.puces) return [entree];
    const nomme = entree.texte === texteDesPuces(entree.puces);
    if (nomme && pieces.length === 0) return id === enEdition ? [{ id, texte: "", pieces }] : [];
    return [{ id, texte: nomme ? texteParDefaut(pieces) : entree.texte, pieces }];
  });
}

export const sansVides = (file: readonly EntreeFile[]): EntreeFile[] =>
  file.filter((entree) => entree.texte !== "");

/** Ce que l'utilisateur a écrit dans la file, sans les textes qui ne font que nommer des fichiers. */
export function textesEcrits(file: readonly EntreeFile[]): string {
  return file
    .filter(({ texte, puces, pieces }) =>
      puces ? texte !== texteDesPuces(puces) : texte !== texteParDefaut(pieces),
    )
    .map((entree) => entree.texte)
    .join("\n\n");
}

export function modifierDansLaFile(
  file: readonly EntreeFile[],
  index: number,
  texte: string,
): EntreeFile[] {
  return file.map((entree, i) => (i === index ? { ...entree, texte } : entree));
}

export function supprimerDeLaFile(file: readonly EntreeFile[], index: number): EntreeFile[] {
  return file.filter((_, i) => i !== index);
}

/**
 * Le premier message de la file part si rien ne la retient (tour, validation, erreur, arrêt) et
 * s'il n'est ni en cours de modification, ni en attente de ses pièces.
 */
export function prochainEnvoi(
  file: readonly EntreeFile[],
  etat: EtatTour,
): { message: EntreeFile; file: EntreeFile[] } | null {
  if (etat.tourEnCours || etat.validationEnAttente || etat.erreur || etat.arrete) return null;
  const [message, ...reste] = file;
  if (message === undefined || message.puces) return null;
  if (etat.enEdition && message.id === etat.enEdition) return null;
  return { message, file: reste };
}
