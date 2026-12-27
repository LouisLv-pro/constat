/**
 * Logique pure du contrôle des chiffres dans la conversation (spec 40).
 *
 * Les positions (`debut`, `fin`) viennent du serveur (`chiffres.preuves`) sur le texte brut du
 * dernier message de l'IA (blocs de texte joints par une espace).
 */

export type EtatChiffre = "retrouve" | "exempte" | "absent";

export interface CelluleChiffre {
  analyse: string;
  colonne: string;
  ligne: number;
  repere: Record<string, string>;
}

export type CalculChiffre = "total" | "ecart" | "part" | "variation" | "rapport";

export interface NombreConversation {
  nombre: string;
  debut: number;
  fin: number;
  etat: EtatChiffre;
  cellules: CelluleChiffre[];
  plusieurs?: boolean;
  raison?: string;
  /** Spec 75 : calcul simple qui a retrouvé le nombre (total, ecart, part, variation, rapport). */
  calcul?: CalculChiffre | string;
}

export interface ChiffresDuTour {
  message: string;
  nombres: NombreConversation[];
}

export type SegmentChiffre =
  | { type: "texte"; texte: string }
  | { type: "absent"; texte: string; entree: NombreConversation }
  | { type: "retrouve"; texte: string; entree: NombreConversation };

export const BULLE_ABSENT = "Ce nombre ne vient d'aucune analyse de cette conversation.";

/** Indice discret d'un nombre retrouvé dont la cellule n'est pas citable (colonne sensible). */
export const BULLE_VERIFIE = "Ce nombre est vérifié dans les analyses.";

const LIBELLES_CALCUL: Record<string, string> = {
  total: "total",
  ecart: "écart",
  part: "part",
  variation: "variation",
  rapport: "rapport",
};

/** Spec 75 : bulle d'un nombre retrouvé par un calcul sur des cellules de l'analyse. */
export function bulleCalcul(calcul: string): string {
  return `Calculé à partir de cellules de l'analyse (${LIBELLES_CALCUL[calcul] ?? calcul})`;
}

const LIGNE_ANCIENS_MESSAGES = "contrôle non rejoué pour les anciens messages";

/**
 * Égalité par valeur de données JSON (marques du contrôle) : `stream.values` change d'identité à
 * chaque morceau reçu, pas les marques d'un ancien message. Sert de comparateur à `memo`.
 */
export function memesDonnees(a: unknown, b: unknown): boolean {
  return a === b || JSON.stringify(a) === JSON.stringify(b);
}

/**
 * Reconstruit le texte brut d'un message comme le serveur (`middleware._texte_du_message`) :
 * une chaîne est rendue telle quelle ; une liste de blocs joint les blocs de texte par une espace.
 */
export function texteBrutMessage(message: { content: unknown; text?: string }): string {
  const { content } = message;
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    const blocs: string[] = [];
    for (const bloc of content) {
      if (
        typeof bloc === "object" &&
        bloc !== null &&
        "text" in bloc &&
        typeof (bloc as { text: unknown }).text === "string"
      ) {
        blocs.push((bloc as { text: string }).text);
      }
    }
    return blocs.join(" ");
  }
  return typeof message.text === "string" ? message.text : "";
}

/**
 * Rend les nombres contrôlés de ce message, ou `null` si `chiffresDuTour` est absent ou porte sur
 * un autre message du fil.
 */
export function chiffresDuMessage(
  chiffresDuTour: ChiffresDuTour | null | undefined,
  idMessage: string | undefined,
): NombreConversation[] | null {
  if (!chiffresDuTour || !idMessage || chiffresDuTour.message !== idMessage) return null;
  return chiffresDuTour.nombres;
}

/**
 * Ligne discrète sous une réponse de l'assistant :
 * - compte les seuls nombres `absent` quand le message porte ses marques (`null` s'il n'y en a aucun) ;
 * - dit que le contrôle n'est pas rejoué pour un ancien message sans marques (`estAncien` vrai) ;
 * - `null` sinon (contrôle coupé, tour arrêté, ou message sans marques hors ancien tour).
 */
export function ligneChiffres(
  chiffresDuTour: ChiffresDuTour | null | undefined,
  idMessage: string | undefined,
  estAncien = false,
): string | null {
  const nombres = chiffresDuMessage(chiffresDuTour, idMessage);
  if (nombres !== null) {
    const absents = nombres.filter((n) => n.etat === "absent").length;
    if (absents === 0) return null;
    if (absents === 1) return "1 nombre non retrouvé dans les analyses";
    return `${absents} nombres non retrouvés dans les analyses`;
  }
  return estAncien ? LIGNE_ANCIENS_MESSAGES : null;
}

/**
 * Le serveur compte `debut`/`fin` en points de code (Python), le navigateur en unités UTF-16 :
 * après un caractère hors BMP (émoji), les deux divergent. Convertit les positions sur le texte du
 * message et écarte toute entrée dont la tranche n'est pas exactement `nombre` : un nombre mal
 * placé n'est jamais souligné ni cliquable.
 */
export function positionsUtf16(
  texte: string,
  nombres: readonly NombreConversation[],
): NombreConversation[] {
  // `decalages[i]` : indice UTF-16 du point de code `i` ; le dernier élément est `texte.length`.
  const decalages: number[] = [];
  let unites = 0;
  for (const caractere of texte) {
    decalages.push(unites);
    unites += caractere.length;
  }
  decalages.push(unites);
  const resultat: NombreConversation[] = [];
  for (const entree of nombres) {
    if (entree.etat === "exempte") {
      resultat.push(entree);
      continue;
    }
    if (!Number.isInteger(entree.debut) || !Number.isInteger(entree.fin)) continue;
    if (entree.debut < 0 || entree.fin <= entree.debut || entree.fin >= decalages.length) continue;
    const debut = decalages[entree.debut];
    const fin = decalages[entree.fin];
    if (debut === undefined || fin === undefined) continue;
    if (texte.slice(debut, fin) !== entree.nombre) continue;
    resultat.push({ ...entree, debut, fin });
  }
  return resultat;
}

/**
 * Découpe une tranche de texte commençant à l'indice global `decalage` en segments texte / absent /
 * retrouvé d'après `debut` et `fin`. Les nombres `exempte` et les bornes invalides ou hors tranche
 * restent en texte simple sans altérer aucun caractère.
 */
export function decouperTexteChiffres(
  texte: string,
  nombres: readonly NombreConversation[],
  decalage = 0,
): SegmentChiffre[] {
  if (texte.length === 0) return [];
  const finTranche = decalage + texte.length;
  const valides = nombres
    .filter(
      (n) =>
        (n.etat === "absent" || n.etat === "retrouve") &&
        Number.isInteger(n.debut) &&
        Number.isInteger(n.fin) &&
        n.debut >= 0 &&
        n.fin > n.debut &&
        n.debut >= decalage &&
        n.fin <= finTranche,
    )
    .sort((a, b) => a.debut - b.debut || b.fin - a.fin);

  if (valides.length === 0) return [{ type: "texte", texte }];

  const segments: SegmentChiffre[] = [];
  let curseur = 0;
  for (const entree of valides) {
    const debutLocal = entree.debut - decalage;
    const finLocal = entree.fin - decalage;
    if (debutLocal < curseur) continue;
    if (debutLocal > curseur) {
      segments.push({ type: "texte", texte: texte.slice(curseur, debutLocal) });
    }
    segments.push({
      type: entree.etat === "absent" ? "absent" : "retrouve",
      texte: texte.slice(debutLocal, finLocal),
      entree,
    });
    curseur = finLocal;
  }
  if (curseur < texte.length) {
    segments.push({ type: "texte", texte: texte.slice(curseur) });
  }
  return segments;
}

/** Première cellule de preuve d'un nombre `retrouve`, ou `null` pour un nombre absent/exempté/caché. */
export function preuveDeNombre(entree: NombreConversation): CelluleChiffre | null {
  if (entree.etat !== "retrouve" || entree.cellules.length === 0) return null;
  return entree.cellules[0] ?? null;
}

/** Ouvre la preuve d'un nombre `retrouve` (et rend `true`), ignore les autres (`false`). */
export function ouvrirPreuveNombre(
  entree: NombreConversation,
  onOuvrir: (cellule: CelluleChiffre, entree: NombreConversation) => void,
): boolean {
  const cellule = preuveDeNombre(entree);
  if (!cellule) return false;
  onOuvrir(cellule, entree);
  return true;
}
