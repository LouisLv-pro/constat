// Spec 46, liste des conversations : épinglés en tête, archivage avec bandeau « Annuler »,
// pages sans doublon, filtre sur le titre, touche Entrée pour chercher, pastille de tour en cours.
// Fonctions pures (le minuteur du bandeau est le seul effet, injecté par `creerAnnulationArchivage`).
import type { Conversation } from "@/lib/conversations";
import { normaliserTexte, validerRecherche } from "@/lib/rechercheConversations";

export const DUREE_ANNULATION_ARCHIVE_MS = 5000;

function parRecence(a: Conversation, b: Conversation): number {
  return Date.parse(b.misAJour) - Date.parse(a.misAJour);
}

/** Épinglés d'abord, chaque groupe du plus récent au plus ancien ; archivés masqués par défaut. */
export function organiserConversations(
  conversations: readonly Conversation[],
  { filtre = "", voirArchivees = false }: { filtre?: string; voirArchivees?: boolean } = {},
): { epinglees: Conversation[]; autres: Conversation[] } {
  const requete = normaliserTexte(filtre.trim());
  const visibles = conversations
    .filter((c) => (c.archive === true) === voirArchivees)
    .filter((c) => requete === "" || normaliserTexte(c.titre).includes(requete))
    .sort(parRecence);
  return {
    epinglees: visibles.filter((c) => c.epingle === true),
    autres: visibles.filter((c) => c.epingle !== true),
  };
}

export function appliquerArchivage(
  conversations: readonly Conversation[],
  id: string,
  archive: boolean,
): Conversation[] {
  return conversations.map((c) => (c.id === id ? { ...c, archive } : c));
}

export interface BandeauArchivage {
  id: string;
  message: string;
}

export interface ControleurArchivage {
  archiver: (conversation: Pick<Conversation, "id" | "titre">) => Promise<void>;
  annuler: () => Promise<void>;
  bandeau: () => BandeauArchivage | null;
  fermer: () => void;
}

/** Archive, puis garde « Annuler » pendant `delaiMs` ; un second archivage repart pour le délai. */
export function creerAnnulationArchivage({
  archiver,
  delaiMs = DUREE_ANNULATION_ARCHIVE_MS,
  surChangement = () => undefined,
  message = "Conversation archivée.",
}: {
  archiver: (id: string, archive: boolean) => Promise<void> | void;
  delaiMs?: number;
  surChangement?: () => void;
  /** Texte du bandeau (spec 70 : supports et projets ont le même geste). */
  message?: string;
}): ControleurArchivage {
  let bandeau: BandeauArchivage | null = null;
  let minuteur: ReturnType<typeof setTimeout> | undefined;

  function fermer() {
    clearTimeout(minuteur);
    minuteur = undefined;
    if (bandeau === null) return;
    bandeau = null;
    surChangement();
  }

  return {
    async archiver(conversation) {
      await archiver(conversation.id, true);
      clearTimeout(minuteur);
      bandeau = { id: conversation.id, message };
      minuteur = setTimeout(fermer, delaiMs);
      surChangement();
    },
    async annuler() {
      if (bandeau === null) return;
      const { id } = bandeau;
      fermer();
      await archiver(id, false);
    },
    bandeau: () => bandeau,
    fermer,
  };
}

/** Ajoute la page suivante sans doublon d'identifiant ; ne modifie pas les tableaux reçus. */
export function fusionnerPages(
  existantes: readonly Conversation[],
  suivantes: readonly Conversation[],
): Conversation[] {
  const vus = new Set(existantes.map((c) => c.id));
  return [...existantes, ...suivantes.filter((c) => !vus.has(c.id))];
}

/**
 * Relecture de la première page : elle remplace les fils qu'elle contient (statuts, titres à
 * jour) et garde les pages suivantes déjà chargées, c'est-à-dire les fils plus anciens que son
 * dernier. Un fil de l'ancienne première page absent de la nouvelle a disparu : il part.
 * `aPlus` reste celui de la dernière page chargée tant qu'il y en a une au-delà de la première.
 */
export function fusionnerRelecture(
  chargees: readonly Conversation[],
  premierePage: { conversations: readonly Conversation[]; aPlus: boolean },
  aPlusChargees: boolean,
): { conversations: Conversation[]; aPlus: boolean } {
  const page = premierePage.conversations;
  const dernier = page[page.length - 1];
  if (!premierePage.aPlus || !dernier) {
    return { conversations: [...page], aPlus: premierePage.aPlus };
  }
  const limite = Date.parse(dernier.misAJour);
  const vus = new Set(page.map((c) => c.id));
  const anciens = chargees.filter((c) => !vus.has(c.id) && Date.parse(c.misAJour) <= limite);
  return {
    conversations: [...page, ...anciens],
    aPlus: anciens.length > 0 ? aPlusChargees : premierePage.aPlus,
  };
}

export type ActionFiltre =
  | { action: "chercher"; requete: string }
  | { action: "refuser"; message: string }
  | { action: "aucune" };

/** Entrée (hors composition) lance la recherche dans les messages ; moins de 3 caractères : refus. */
export function actionToucheFiltre(
  touche: { key: string; isComposing?: boolean },
  valeur: string,
): ActionFiltre {
  if (touche.key !== "Enter" || touche.isComposing) return { action: "aucune" };
  const validation = validerRecherche(valeur);
  return validation.ok
    ? { action: "chercher", requete: validation.requete }
    : { action: "refuser", message: validation.message };
}

/**
 * Un champ vidé, ou dont le texte n'est plus la `requete` cherchée, quitte la recherche dans les
 * messages et revient à la liste.
 */
export function viderQuitteRecherche(valeur: string, requete = valeur.trim()): boolean {
  const texte = valeur.trim();
  return texte === "" || texte !== requete;
}

export const AUCUN_RESULTAT = "Aucune conversation ne contient ce texte.";

export function messageResultatsRecherche(resultats: readonly unknown[]): string | null {
  return resultats.length === 0 ? AUCUN_RESULTAT : null;
}

export interface EtatTours {
  filAffiche: string | null;
  enCours: readonly string[];
}

export function etatToursInitial(filAffiche: string | null = null): EtatTours {
  return { filAffiche, enCours: [] };
}

export function marquerEnCours(etat: EtatTours, id: string): EtatTours {
  return etat.enCours.includes(id) ? etat : { ...etat, enCours: [...etat.enCours, id] };
}

export function marquerTermine(etat: EtatTours, id: string): EtatTours {
  return etat.enCours.includes(id)
    ? { ...etat, enCours: etat.enCours.filter((autre) => autre !== id) }
    : etat;
}

/** Changer de fil n'arrête pas le tour : seul le fil affiché change. */
export function changerFilAffiche(etat: EtatTours, autreId: string | null): EtatTours {
  return { ...etat, filAffiche: autreId };
}

/** Pastille : tour suivi ici, ou statut `busy` lu sur le serveur. */
export function aPastilleEnCours(
  etat: EtatTours,
  conversation: Pick<Conversation, "id" | "enCours">,
): boolean {
  return conversation.enCours === true || etat.enCours.includes(conversation.id);
}
