// Spec 61 : niveau de réflexion d'une conversation. Logique pure du sélecteur « Réflexion ».
// `null` désigne « Auto » : aucun niveau envoyé, le fournisseur applique son défaut.

import { estNiveauReflexion, NIVEAUX_REFLEXION, type NiveauReflexion } from "@/lib/etatInterface";

const LIBELLES: Record<NiveauReflexion, string> = {
  low: "Légère",
  medium: "Moyenne",
  high: "Poussée",
  xhigh: "Très poussée",
  max: "Maximale",
};

export function libelleReflexion(niveau: string | null): string {
  return estNiveauReflexion(niveau) ? LIBELLES[niveau] : "Auto";
}

/** Libellé d'un niveau lu dans le détail du tour ; une valeur inconnue reste telle quelle. */
export function libelleNiveauTour(niveau: string): string {
  return estNiveauReflexion(niveau) ? LIBELLES[niveau] : niveau;
}

export interface OptionReflexion {
  valeur: NiveauReflexion | null;
  libelle: string;
  mention: string | null;
  coche: boolean;
}

/** Les niveaux du modèle, sans valeur hors des cinq niveaux, rangés de `low` à `max`. */
function niveauxValides(niveaux: readonly string[]): NiveauReflexion[] {
  return NIVEAUX_REFLEXION.filter((niveau) => niveaux.includes(niveau));
}

/** Lignes du menu : « Auto » puis les niveaux du modèle. `null` : le modèle n'en a aucun. */
export function menuReflexion(
  niveaux: readonly string[],
  defaut: string | null,
  courant: string | null,
  defautHarnais: string | null = null,
): OptionReflexion[] | null {
  const valides = niveauxValides(niveaux);
  if (valides.length === 0) return null;
  // Défaut du harnais posé et déclaré par le modèle : c'est lui qu'« Auto » applique.
  const harnais =
    estNiveauReflexion(defautHarnais) && valides.includes(defautHarnais) ? defautHarnais : null;
  const auto: OptionReflexion = {
    valeur: null,
    libelle: harnais
      ? `Auto (${LIBELLES[harnais]})`
      : estNiveauReflexion(defaut)
        ? `Auto (${LIBELLES[defaut]})`
        : "Auto",
    mention: harnais ? "défaut du harnais" : "défaut du fournisseur",
    coche: courant === null,
  };
  return [
    auto,
    ...valides.map((valeur) => ({
      valeur,
      libelle: LIBELLES[valeur],
      mention: null,
      coche: courant === valeur,
    })),
  ];
}

export interface BoutonReflexion {
  libelle: string;
  nomAccessible: string;
  verrouille: boolean;
  raison: string | null;
}

/** Bouton du sélecteur : le niveau de l'agent, s'il en fixe un, l'emporte sur celui du fil. */
export function boutonReflexion({
  courant,
  agent,
  niveaux,
}: {
  courant: string | null;
  agent: string | null;
  /** Niveaux du modèle retenu ; omis : on ne vérifie pas que l'agent en fait partie. */
  niveaux?: readonly string[];
}): BoutonReflexion {
  const verrouille = estNiveauReflexion(agent);
  if (verrouille && niveaux !== undefined && !niveaux.includes(agent)) {
    // Le serveur ignore un niveau que le modèle ne déclare pas.
    return {
      libelle: "Auto",
      nomAccessible: "Réflexion : Auto",
      verrouille: true,
      raison: "Le niveau de l'agent n'existe pas pour ce modèle.",
    };
  }
  const libelle = libelleReflexion(verrouille ? agent : courant);
  return {
    libelle,
    nomAccessible: `Réflexion : ${libelle}`,
    verrouille,
    raison: verrouille ? "Le niveau est fixé par l'agent choisi." : null,
  };
}

/**
 * Niveau de la conversation après un changement de modèle : le niveau mémorisé pour ce modèle,
 * sinon le niveau courant s'il existe pour lui, sinon le plus proche (au-dessus d'abord), sinon
 * « Auto ».
 */
export function niveauApresChangement({
  courant,
  niveaux,
  memorise,
}: {
  courant: string | null;
  niveaux: readonly string[];
  memorise: string | null;
}): NiveauReflexion | null {
  const valides = niveauxValides(niveaux);
  if (valides.length === 0) return null;
  if (estNiveauReflexion(memorise) && valides.includes(memorise)) return memorise;
  if (!estNiveauReflexion(courant)) return null;
  if (valides.includes(courant)) return courant;
  const rang = NIVEAUX_REFLEXION.indexOf(courant);
  const auDessus = valides.find((n) => NIVEAUX_REFLEXION.indexOf(n) > rang);
  if (auDessus) return auDessus;
  const enDessous = valides.filter((n) => NIVEAUX_REFLEXION.indexOf(n) < rang);
  return enDessous[enDessous.length - 1] ?? null;
}

/**
 * Ce que l'envoi ajoute à l'entrée du graphe. Niveau résolu : la clé est toujours présente
 * (`null` : Auto). Pas résolu (catalogue absent, fil en chargement) : aucune clé, le point de
 * reprise garde le niveau du fil au lieu de le remettre en Auto.
 */
export function champRaisonnement(
  niveau: string | null,
  resolu = true,
): { raisonnement?: string | null } {
  if (!resolu) return {};
  return { raisonnement: estNiveauReflexion(niveau) ? niveau : null };
}
