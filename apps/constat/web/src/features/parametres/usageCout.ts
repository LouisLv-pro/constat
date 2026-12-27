// Spec 33 : formatage des coûts et note d'estimation dans la rubrique « Usage et coût ».

export type OrigineUsage = "rapporte" | "estime" | "inconnu";

import { formatDollars } from "@/lib/format";

/** Coût affiché dans une cellule du tableau d'usage. */
export function libelleCout(cout: number | null, origine: OrigineUsage): string {
  if (origine === "inconnu" || cout === null) return "coût inconnu";
  const montant = cout > 0 && cout < 0.01 ? "< 0,01 $" : `${formatDollars.format(cout)} $`;
  return origine === "estime" ? `${montant} (estimé)` : montant;
}

/** Note affichée sous le tableau dès qu'au moins un coût de la période est estimé. */
export function notePrixEstimes(estime: boolean): string | null {
  return estime ? "Prix estimés d'après modeles.json." : null;
}
