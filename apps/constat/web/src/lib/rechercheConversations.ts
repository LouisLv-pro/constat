// Spec 46, « Filtre et recherche » : normalisation, validation et extrait d'une recherche dans
// les messages des fils. Fonctions pures, sans réseau : `lib/conversations.ts` lit les fils.
// Tout texte lu ici est non fiable : il est rendu en texte par l'interface, jamais interprété.

export const LONGUEUR_MIN_RECHERCHE = 3;
export const LONGUEUR_EXTRAIT = 160;

export interface BlocTexte {
  type: string;
  text?: string;
}

export interface MessageRecherche {
  type?: string;
  role?: string;
  content: string | readonly BlocTexte[];
}

export type ValidationRecherche = { ok: true; requete: string } | { ok: false; message: string };

const MARQUE = /\p{M}/gu;

/** Un caractère normalisé : minuscules, sans accent. Peut donner 0, 1 ou plusieurs caractères. */
function normaliserCaractere(caractere: string): string {
  return caractere.normalize("NFD").replace(MARQUE, "").toLowerCase();
}

/** Minuscules, sans accent ni diacritique. */
export function normaliserTexte(texte: string): string {
  let sortie = "";
  for (const caractere of texte) sortie += normaliserCaractere(caractere);
  return sortie;
}

export function validerRecherche(texte: string): ValidationRecherche {
  const requete = texte.trim();
  if (requete.length < LONGUEUR_MIN_RECHERCHE) {
    return {
      ok: false,
      message: `Tape au moins ${LONGUEUR_MIN_RECHERCHE} caractères pour chercher dans les messages.`,
    };
  }
  return { ok: true, requete };
}

const ROLES_CHERCHES = new Set(["human", "user", "ai", "assistant"]);
const BLOCS_CONTEXTE = /<contexte_(projet|tour)>[\s\S]*?(?:<\/contexte_\1>|$)/g;

function texteDuMessage(message: MessageRecherche): string | null {
  const role = message.type ?? message.role;
  if (role === undefined || !ROLES_CHERCHES.has(role)) return null;
  const brut =
    typeof message.content === "string"
      ? message.content
      : message.content.map((bloc) => (bloc.type === "text" ? (bloc.text ?? "") : "")).join("");
  return brut.replace(BLOCS_CONTEXTE, " ").replace(/\s+/g, " ").trim();
}

/** Position, dans `texte`, de la première occurrence de `requeteNormalisee` (sans casse ni accent). */
function positionOccurrence(texte: string, requeteNormalisee: string): number {
  let normalise = "";
  const origine: number[] = [];
  let index = 0;
  for (const caractere of texte) {
    const forme = normaliserCaractere(caractere);
    for (let i = 0; i < forme.length; i++) origine.push(index);
    normalise += forme;
    index += caractere.length;
  }
  const trouve = normalise.indexOf(requeteNormalisee);
  return trouve === -1 ? -1 : (origine[trouve] ?? -1);
}

function decouper(texte: string, position: number, longueurRequete: number): string {
  if (texte.length <= LONGUEUR_EXTRAIT) return texte;
  // Deux caractères sont gardés pour les points de suspension.
  const utile = LONGUEUR_EXTRAIT - 2;
  const marge = Math.max(0, Math.floor((utile - longueurRequete) / 2));
  let debut = Math.max(0, position - marge);
  let fin = debut + utile;
  if (fin > texte.length) {
    fin = texte.length;
    debut = Math.max(0, fin - utile);
  }
  return `${debut > 0 ? "…" : ""}${texte.slice(debut, fin)}${fin < texte.length ? "…" : ""}`;
}

/**
 * Extrait d'au plus 160 caractères autour de la première occurrence de `texte` dans un message de
 * l'utilisateur ou de l'assistant. Les résultats d'outils, les messages système et les blocs de
 * contexte ne sont pas cherchés. `null` si rien ne correspond.
 */
export function extraireExtrait(
  messages: readonly MessageRecherche[],
  texte: string,
): string | null {
  const requete = normaliserTexte(texte.trim());
  if (requete === "") return null;
  for (const message of messages) {
    const contenu = texteDuMessage(message);
    if (!contenu) continue;
    const position = positionOccurrence(contenu, requete);
    if (position !== -1) return decouper(contenu, position, texte.trim().length);
  }
  return null;
}
