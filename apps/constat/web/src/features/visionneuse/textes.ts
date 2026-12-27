// Chemins des textes d'un support (spec 14) et diapositives qui les montrent (spec 55). Un texte
// a le chemin de la demande (`titre`, `sections[0].titre`, `sections[0].diapositives[1].commentaire`,
// `conclusion[2]`) ; une diapositive a le sien (`couverture`, `sommaire`, `sections[0]`,
// `sections[0].diapositives[1]`, `conclusion`, `annexes`). Le web ne devine rien d'autre : un
// texte n'est modifiable que si `lire_textes` le rend.

import type { Diapositive } from "./types";

export const CHEMIN_TITRE = "titre";
export const CHEMIN_SOUS_TITRE = "sous_titre";

/** Champs d'une diapositive de preuve qui sont des textes de la demande. */
export type ChampPreuve = "titre" | "sous_titre" | "commentaire" | "mesure" | `points[${number}]`;

const RE_INTERCALAIRE = /^sections\[\d+\]$/;
const RE_TITRE_SECTION = /^(sections\[\d+\])\.titre$/;
const RE_TEXTE_PREUVE = /^(sections\[\d+\]\.diapositives\[\d+\])\.(?:[a-z_]+|points\[\d+\])$/;
const RE_ACTION = /^conclusion\[\d+\]$/;

/** Titre de la section `i` (sommaire, intercalaire). */
export function cheminTitreSection(i: number): string {
  return `sections[${i}].titre`;
}

/** Titre d'un intercalaire de section ; `null` pour l'intercalaire « Annexes », ajouté par le code. */
export function cheminTitreIntercalaire(cheminDiapositive: string): string | null {
  return RE_INTERCALAIRE.test(cheminDiapositive) ? `${cheminDiapositive}.titre` : null;
}

/** Un champ d'une diapositive de preuve (annexe comprise : elle garde son chemin de demande). */
export function cheminTextePreuve(cheminDiapositive: string, champ: ChampPreuve): string {
  return `${cheminDiapositive}.${champ}`;
}

/** L'action `k` de la conclusion. */
export function cheminAction(k: number): string {
  return `conclusion[${k}]`;
}

/** Le point `k` d'une diapositive (message d'une synthèse, action d'une recommandation). */
export function cheminPoint(cheminDiapositive: string, k: number): string {
  return `${cheminDiapositive}.points[${k}]`;
}

/**
 * Chemin de la diapositive qui montre un texte, ou `null` si aucune ne le montre. Le titre d'une
 * section sans intercalaire (support à une section) mène à sa première diapositive.
 */
export function diapositiveDuTexte(
  cheminTexte: string,
  diapositives: readonly Diapositive[],
): string | null {
  const existe = (chemin: string) => diapositives.some((d) => d.chemin === chemin);
  if (cheminTexte === CHEMIN_TITRE || cheminTexte === CHEMIN_SOUS_TITRE) {
    return existe("couverture") ? "couverture" : null;
  }
  if (RE_ACTION.test(cheminTexte)) return existe("conclusion") ? "conclusion" : null;
  const section = RE_TITRE_SECTION.exec(cheminTexte)?.[1];
  if (section) {
    if (existe(section)) return section;
    return diapositives.find((d) => d.chemin.startsWith(`${section}.`))?.chemin ?? null;
  }
  const preuve = RE_TEXTE_PREUVE.exec(cheminTexte)?.[1];
  if (preuve) return existe(preuve) ? preuve : null;
  return null;
}
