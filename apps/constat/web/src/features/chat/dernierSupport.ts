import type { Artefact } from "./types";

/** Dernier support produit dans un fil, ou `null` (état absent, vieux fil sans la clé, liste vide). */
export function dernierSupport(
  etat: { artefacts?: Artefact[] } | null | undefined,
): Artefact | null {
  const artefacts = etat?.artefacts;
  return artefacts?.[artefacts.length - 1] ?? null;
}
