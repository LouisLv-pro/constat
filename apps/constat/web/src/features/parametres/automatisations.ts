// Spec 14 : affichage d'une automatisation. Logique pure.

/**
 * Noms des tables attendues. La forme de `sources` n'est pas fixée par la spec : un dict par
 * table, ou une liste de `{ table, colonnes }` (ou de noms), sont acceptés.
 */
export function nomsSources(sources: unknown): string[] {
  if (Array.isArray(sources)) {
    return sources.flatMap((s: unknown) => {
      if (typeof s === "string") return [s];
      const table = (s as { table?: unknown } | null)?.table;
      return typeof table === "string" ? [table] : [];
    });
  }
  if (sources && typeof sources === "object") return Object.keys(sources);
  return [];
}

/** « jamais » ou la date locale lisible de la dernière exécution. */
export function libelleExecution(date: string | null): string {
  if (!date) return "jamais";
  const valeur = new Date(date);
  if (Number.isNaN(valeur.getTime())) return date;
  return valeur.toLocaleString("fr-FR", { dateStyle: "medium", timeStyle: "short" });
}

/** « 2 chiffres non vérifiés », ou null quand il n'y en a pas. */
export function libelleNonVerifies(
  textes: { nombres: (string | number)[] }[] | undefined,
): string | null {
  const total = (textes ?? []).reduce((somme, t) => somme + t.nombres.length, 0);
  if (total === 0) return null;
  return `${total} chiffre${total > 1 ? "s" : ""} non vérifié${total > 1 ? "s" : ""}`;
}
