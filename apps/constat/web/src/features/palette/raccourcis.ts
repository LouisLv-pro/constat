// Spec 43 : correspondance des raccourcis clavier, règles de blocage (champ, dialogue), formatage
// selon la plateforme, et cycle F6 / ⇧F6 sur les quatre zones accessibles.
import type { Commande, EtatCommandes } from "./registre";

export const ZONES_NAVIGATION = ["barre", "conversation", "saisie", "support"] as const;

export type IdZone = (typeof ZONES_NAVIGATION)[number];

export const NOMS_ZONES: Record<IdZone, string> = {
  barre: "Barre du projet",
  conversation: "Conversation",
  saisie: "Saisie du message",
  support: "Panneau du support",
};

export interface ToucheClavier {
  key: string;
  /** Touche physique (`KeyboardEvent.code`), indépendante de la disposition du clavier. */
  code?: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  isComposing?: boolean;
}

export interface ContexteRaccourci {
  mac: boolean;
  dansUnChamp: boolean;
  dialogueOuvert: boolean;
  etat: EtatCommandes;
}

function analyserRaccourci(raccourci: string): {
  mod: boolean;
  shift: boolean;
  alt: boolean;
  touche: string;
} {
  const morceaux = raccourci.split("+");
  const touche = morceaux[morceaux.length - 1] ?? "";
  const modificateurs = new Set(morceaux.slice(0, -1));
  return {
    mod: modificateurs.has("Mod"),
    shift: modificateurs.has("Shift"),
    alt: modificateurs.has("Alt"),
    touche,
  };
}

/** Raccourci à une seule touche (comme `?`) qui ne doit jamais se déclencher dans un champ. */
function estToucheSeule(raccourci: string): boolean {
  const { mod, alt, touche } = analyserRaccourci(raccourci);
  if (mod || alt) return false;
  return !/^F\d+$/i.test(touche);
}

const SANS_JUGEMENT_MAJ = new Set(["?", "."]);

/** Touche physique (`KeyboardEvent.code`) des caractères de ponctuation difficiles en AZERTY. */
const CODES_PHYSIQUES: Record<string, string> = {
  "[": "BracketLeft",
  "]": "BracketRight",
  "\\": "Backslash",
};

/** Vrai si l'événement clavier correspond au raccourci canonique sur la plateforme donnée. */
export function correspondRaccourci(
  raccourci: string,
  touche: ToucheClavier,
  mac: boolean,
): boolean {
  const attendu = analyserRaccourci(raccourci);
  if (touche.altKey !== attendu.alt) return false;

  if (attendu.mod) {
    const bonMod = mac ? touche.metaKey && !touche.ctrlKey : touche.ctrlKey && !touche.metaKey;
    if (!bonMod) return false;
  } else if (touche.metaKey || touche.ctrlKey) {
    return false;
  }

  // `?` et `.` demandent souvent Maj (AZERTY) : on ne juge pas `shiftKey` pour ces caractères.
  if (!SANS_JUGEMENT_MAJ.has(attendu.touche) && touche.shiftKey !== attendu.shift) return false;

  if (/^[a-zA-Z]$/.test(attendu.touche)) {
    return touche.key.toLowerCase() === attendu.touche.toLowerCase();
  }
  // `[`, `]` et `\` demandent Option ou Maj en AZERTY sur Mac : la touche physique (`code`)
  // suffit, à la place où ces caractères sont sur un clavier QWERTY.
  const physique = CODES_PHYSIQUES[attendu.touche];
  if (physique !== undefined && touche.code === physique) return true;
  return touche.key === attendu.touche;
}

/** Vrai si l'élément est un champ de saisie ou une zone éditable. */
export function estDansUnChamp(
  cible: { tagName?: string; isContentEditable?: boolean } | null,
): boolean {
  if (!cible) return false;
  if (cible.isContentEditable) return true;
  const balise = cible.tagName?.toUpperCase();
  return balise === "INPUT" || balise === "TEXTAREA" || balise === "SELECT";
}

/**
 * Trouve la commande disponible qui correspond à la touche dans le contexte donné, ou `null`.
 * Aucun raccourci ne part quand une boîte de dialogue est ouverte ni pendant une composition IME ;
 * les touches seules (`?`) sont ignorées dans un champ de saisie.
 */
export function resoudreRaccourci(
  commandes: readonly Commande[],
  touche: ToucheClavier,
  contexte: ContexteRaccourci,
): Commande | null {
  if (contexte.dialogueOuvert || touche.isComposing) return null;

  for (const commande of commandes) {
    if (!commande.raccourci) continue;
    if (contexte.dansUnChamp && estToucheSeule(commande.raccourci)) continue;
    if (!correspondRaccourci(commande.raccourci, touche, contexte.mac)) continue;
    if (!commande.disponible(contexte.etat)) continue;
    return commande;
  }
  return null;
}

/** Formate un raccourci canonique pour l'affichage (`⌘` sur macOS, `Ctrl` ailleurs). */
export function formaterRaccourci(raccourci: string, mac: boolean): string {
  const { mod, shift, alt, touche } = analyserRaccourci(raccourci);
  const parties: string[] = [];
  if (mod) parties.push(mac ? "⌘" : "Ctrl");
  if (alt) parties.push(mac ? "⌥" : "Alt");
  if (shift) parties.push(mac ? "⇧" : "Maj");
  parties.push(touche);
  return mac ? parties.join("") : parties.join("+");
}

/**
 * Zone suivante (F6) ou précédente (⇧F6) dans l'ordre fixe de `ZONES_NAVIGATION`, en sautant
 * toute zone absente. Rend `null` si aucune zone n'est présente.
 */
export function zoneSuivante(
  courante: IdZone | null,
  presentes: readonly IdZone[],
  direction: "suivante" | "precedente",
): IdZone | null {
  const ordonnees = ZONES_NAVIGATION.filter((z) => presentes.includes(z));
  if (ordonnees.length === 0) return null;

  const indice = courante !== null ? ordonnees.indexOf(courante) : -1;
  if (indice === -1) {
    return direction === "suivante"
      ? (ordonnees[0] ?? null)
      : (ordonnees[ordonnees.length - 1] ?? null);
  }
  const pas = direction === "suivante" ? 1 : -1;
  return ordonnees[(indice + pas + ordonnees.length) % ordonnees.length] ?? null;
}
