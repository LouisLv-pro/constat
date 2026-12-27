// Spec 91, pièces jointes : type et fonctions pures. Le message ne porte qu'une référence, jamais le
// contenu du fichier.
import { HumanMessage } from "@langchain/core/messages";
import { classerFichierDepot, type DestinationDepot } from "@/lib/depotPartout";
import type { FeuilleClasseur } from "@/lib/projets";

export interface PieceJointe {
  nature: "source" | "document";
  /** Nom de la table (source) ou identifiant (document) rendu par le dépôt. */
  id: string;
  /** Nom du fichier joint. */
  nom: string;
}

/** Une pièce pas encore envoyée, au-dessus du champ. */
export interface Puce {
  cle: number;
  fichier: File;
  destination: DestinationDepot;
  /** Table visée d'après `prevoir_depot`, `null` tant qu'elle n'est pas connue. */
  table: string | null;
  /** Table remplacée par ce fichier, d'après `prevoir_depot`. */
  remplace: string | null;
  /** Dans la file (spec 107) : le remplacement que l'utilisateur a vu avant d'envoyer, ou confirmé. */
  remplaceVu?: string | null;
  /** Feuilles proposées par un classeur qui en a plusieurs. */
  feuilles: FeuilleClasseur[] | null;
  feuille?: string;
  enDepot: boolean;
  erreur: string | null;
  /** Posée une fois le fichier dans le projet : il n'est pas déposé une seconde fois. */
  reference: PieceJointe | null;
}

/** Même valeur que le réglage `MAX_PIECES_PAR_MESSAGE` de l'agent (défaut). */
export const MAX_PIECES_PAR_MESSAGE = 5;

function estPiece(valeur: unknown): valeur is PieceJointe {
  const p = valeur as Partial<PieceJointe> | null;
  return (
    (p?.nature === "source" || p?.nature === "document") &&
    typeof p.id === "string" &&
    typeof p.nom === "string"
  );
}

/** Références bien formées d'un message (`additional_kwargs.pieces`). */
export function lirePieces(message: {
  additional_kwargs?: Record<string, unknown>;
}): PieceJointe[] {
  const pieces = message.additional_kwargs?.pieces;
  return Array.isArray(pieces) ? pieces.filter(estPiece) : [];
}

/**
 * Message à envoyer. Son id est posé ici : renvoyé après une coupure, il remplace le premier envoi
 * au lieu de s'y ajouter.
 */
export function creerMessage(
  texte: string,
  pieces: PieceJointe[] = [],
  id: string = crypto.randomUUID(),
): HumanMessage {
  return new HumanMessage({
    id,
    content: texte,
    ...(pieces.length > 0 ? { additional_kwargs: { pieces } } : {}),
  });
}

/** Texte d'un message envoyé avec des pièces et sans rien d'écrit. */
export function texteParDefaut(pieces: readonly { nom: string }[]): string {
  const noms = pieces.map((p) => p.nom).join(", ");
  return pieces.length > 1 ? `Fichiers joints : ${noms}` : `Fichier joint : ${noms}`;
}

/** Dans la file, cette puce remplacerait une source sans que l'utilisateur l'ait su. */
export const remplacementAConfirmer = (p: Puce): boolean =>
  !p.reference && p.remplace !== null && p.remplace !== p.remplaceVu;

/** Le même texte, avant le dépôt. Un fichier refusé d'office ne partira pas : il n'y est pas. */
export function texteDesPuces(puces: readonly Puce[]): string {
  return texteParDefaut(
    puces.filter((p) => p.destination !== "refuse").map((p) => ({ nom: p.fichier.name })),
  );
}

/**
 * Ajoute des fichiers aux puces, `MAX_PIECES_PAR_MESSAGE` au plus. Un fichier de même nom remplace
 * sa puce. `refuses` : nombre de fichiers laissés de côté faute de place.
 */
export function ajouterPuces(
  puces: readonly Puce[],
  fichiers: readonly File[],
  nouvelleCle: () => number,
): { puces: Puce[]; ajoutees: Puce[]; refuses: number } {
  const suite = [...puces];
  const ajoutees: Puce[] = [];
  let refuses = 0;
  for (const fichier of fichiers) {
    const rang = suite.findIndex((p) => p.fichier.name === fichier.name);
    if (rang < 0 && suite.length >= MAX_PIECES_PAR_MESSAGE) {
      refuses += 1;
      continue;
    }
    const { action } = classerFichierDepot(fichier.name, "projet");
    const puce: Puce = {
      cle: nouvelleCle(),
      fichier,
      destination: action === "source" || action === "document" ? action : "refuse",
      table: null,
      remplace: null,
      feuilles: null,
      enDepot: false,
      erreur: null,
      reference: null,
    };
    if (rang < 0) suite.push(puce);
    else suite[rang] = puce;
    ajoutees.push(puce);
  }
  return { puces: suite, ajoutees, refuses };
}

/**
 * Puces pas encore déposées qui visent la table d'une autre : leur erreur, par clé. La seconde
 * écraserait la première ; on le dit avant tout dépôt.
 */
export function memesSources(puces: readonly Puce[]): Map<number, string> {
  const prises = new Map<string, string>();
  for (const { reference } of puces) {
    if (reference?.nature === "source") prises.set(reference.id, reference.nom);
  }
  const erreurs = new Map<number, string>();
  for (const p of puces) {
    if (p.reference || p.destination !== "source" || p.table === null) continue;
    const autre = prises.get(p.table);
    if (autre === undefined) prises.set(p.table, p.fichier.name);
    else erreurs.set(p.cle, `Même source que ${autre}`);
  }
  return erreurs;
}

/** La pièce n'est plus dans le projet. Une liste non lue (`undefined`) ne permet pas de le dire. */
export function pieceAbsente(
  piece: PieceJointe,
  sources: readonly string[] | undefined,
  documents: readonly { id: string }[] | undefined,
): boolean {
  if (piece.nature === "source") return sources !== undefined && !sources.includes(piece.id);
  return documents !== undefined && !documents.some((d) => d.id === piece.id);
}

/**
 * Fichiers d'un collage à joindre. Vide quand le presse-papiers porte du texte autre que les noms
 * des fichiers : des cellules de tableur, qui viennent souvent avec une image, restent du texte.
 */
export function fichiersColles(donnees: DataTransfer | null): File[] {
  const fichiers = [...(donnees?.files ?? [])];
  if (fichiers.length === 0) return [];
  const texte = donnees?.getData("text/plain").trim() ?? "";
  const noms = new Set(fichiers.map((f) => f.name));
  return texte === "" || texte.split(/\r?\n|\r/).every((l) => noms.has(l.trim())) ? fichiers : [];
}
