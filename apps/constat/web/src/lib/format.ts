// Formats d'affichage communs (fr-FR). Les textes figés par les tests restent identiques.

/** Montants en dollars : deux décimales. */
export const formatDollars = new Intl.NumberFormat("fr-FR", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** Prix par million de tokens : jusqu'à quatre décimales. */
export const formatPrix = new Intl.NumberFormat("fr-FR", {
  minimumFractionDigits: 0,
  maximumFractionDigits: 4,
});

/** Date et heure courtes ; une date illisible est rendue telle quelle. */
export function formaterDateHeure(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });
}

/** « 1 ligne », « 3 lignes » : zéro s'accorde au singulier. */
export function pluriel(nombre: number, mot: string): string {
  return `${nombre} ${mot}${nombre > 1 ? "s" : ""}`;
}

/** Part en pourcentage entier d'une fraction entre 0 et 1. */
export function partEnPourcent(fraction: number): number {
  return Math.round(fraction * 100);
}
