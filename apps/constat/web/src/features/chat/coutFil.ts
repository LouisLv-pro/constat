// Spec 33 : texte du coût affiché dans l'en-tête du fil (coût, origine et part lue en cache).

import { formatDollars, partEnPourcent } from "@/lib/format";

export type OrigineCout = "rapporte" | "estime" | "inconnu";

export interface UsageFil {
  entree: number;
  cache_lu: number;
  cache_ecrit: number;
  sortie: number;
  cout: number | null;
  origine: OrigineCout;
  /** Tokens des appels à un modèle sans prix connu (spec 54) ; absent d'un fil plus ancien. */
  tokens_sans_prix?: number;
}

function formaterMontant(cout: number): string {
  if (cout > 0 && cout < 0.01) return "< 0,01 $";
  return `${formatDollars.format(cout)} $`;
}

/**
 * Résumé affiché dans l'en-tête d'une conversation : coût (avec mention d'estimation si estimé)
 * et part de l'entrée lue en cache quand elle est positive. Chaîne vide pour un fil sans `usage`.
 */
export function texteCoutFil(usage: UsageFil | undefined): string {
  if (!usage) return "";
  let base: string;
  if (usage.origine === "inconnu" || usage.cout === null) {
    base = "coût inconnu";
  } else if (usage.origine === "estime") {
    base = `${formaterMontant(usage.cout)} (estimé)`;
  } else {
    base = formaterMontant(usage.cout);
  }
  const entreeTotale = usage.entree + usage.cache_lu + usage.cache_ecrit;
  const part = entreeTotale > 0 ? partEnPourcent(usage.cache_lu / entreeTotale) : 0;
  return part > 0 ? `${base}, dont ${part} % de l'entrée lue en cache` : base;
}
