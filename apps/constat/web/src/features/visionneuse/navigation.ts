// Navigation dans un support par `chemin` (spec 55) : chaque diapositive a un chemin unique,
// stable d'une version à l'autre quand la structure ne change pas. Deux diaporamas comparés se
// synchronisent par chemin, pas par numéro.

import type { Diapositive } from "./types";

/**
 * Clé de navigation d'une diapositive : son chemin, suivi du rang de sa modalité quand elle est
 * dépliée d'une répétition (spec 77 : les modalités d'une même diapositive partagent son chemin).
 */
export function cleDiapositive(diapositive: Diapositive): string {
  return diapositive.gabarit === "preuve" && typeof diapositive.repetition === "number"
    ? `${diapositive.chemin}#${diapositive.repetition}`
    : diapositive.chemin;
}

/** Index de la diapositive de cette clé (ou, à défaut, la première de ce chemin), ou -1. */
export function indexDuChemin(diapositives: readonly Diapositive[], chemin: string | null): number {
  if (chemin === null) return -1;
  const exact = diapositives.findIndex((d) => cleDiapositive(d) === chemin);
  return exact >= 0 ? exact : diapositives.findIndex((d) => d.chemin === chemin);
}

/** Chemin de la diapositive voisine (`pas` négatif : en arrière), borné au début et à la fin. */
export function cheminVoisin(
  diapositives: readonly Diapositive[],
  chemin: string | null,
  pas: number,
): string | null {
  if (diapositives.length === 0) return null;
  const courant = Math.max(0, indexDuChemin(diapositives, chemin));
  const cible = Math.min(diapositives.length - 1, Math.max(0, courant + pas));
  const voisine = diapositives[cible];
  return voisine ? cleDiapositive(voisine) : null;
}

/**
 * Diapositive qui correspond à un chemin dans un autre support : le même chemin, sinon le plus
 * proche parent qui existe (`sections[1].diapositives[4]` puis `sections[1]`), sinon la première.
 * Accepte aussi le chemin d'un graphique (`….graphiques[0]`).
 */
export function cheminCorrespondant(
  diapositives: readonly Diapositive[],
  chemin: string | null,
): string | null {
  const existants = new Set(diapositives.flatMap((d) => [d.chemin, cleDiapositive(d)]));
  let essai = chemin;
  while (essai) {
    if (existants.has(essai)) return essai;
    const coupe = essai.lastIndexOf(".");
    essai = coupe > 0 ? essai.slice(0, coupe) : null;
  }
  const premiere = diapositives[0];
  return premiere ? cleDiapositive(premiere) : null;
}

const RE_SECTION = /^sections\[(\d+)\]/;

/** Numéro (à partir de 1) de la section d'un chemin, ou `null` hors section. */
export function numeroDeSection(chemin: string): number | null {
  const trouve = RE_SECTION.exec(chemin);
  return trouve ? Number(trouve[1]) + 1 : null;
}

/** Titre de la section qui contient chaque diapositive (par son intercalaire), par chemin. */
export function titresDeSection(diapositives: readonly Diapositive[]): Map<string, string> {
  const titres = new Map<string, string>();
  for (const d of diapositives) if (d.gabarit === "intercalaire") titres.set(d.chemin, d.titre);
  const parChemin = new Map<string, string>();
  for (const d of diapositives) {
    const section =
      RE_SECTION.exec(d.chemin)?.[0] ?? (d.chemin.startsWith("annexes") ? "annexes" : null);
    const titre = section ? titres.get(section) : undefined;
    if (titre !== undefined) parChemin.set(d.chemin, titre);
  }
  return parChemin;
}
