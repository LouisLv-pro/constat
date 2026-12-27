import { useEffect, useState } from "react";

function mouvementReduit(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * Spec 67 : garde affichée une valeur qui vient de passer à `null`, le temps de sa sortie animée.
 * `sortie` est vrai pendant ce temps : l'élément doit alors être `inert` (ni clic ni focus retenus),
 * l'état de l'app ayant déjà changé. En mouvement réduit, la sortie est immédiate.
 * La valeur doit être stable d'un rendu à l'autre (état, chaîne), pas un objet recréé.
 */
export function useSortie<T>(
  valeur: T | null,
  dureeMs: number,
): { rendu: T | null; sortie: boolean } {
  const [retenue, setRetenue] = useState<T | null>(valeur);
  if (valeur !== null && valeur !== retenue) setRetenue(valeur);

  useEffect(() => {
    if (valeur !== null || retenue === null) return;
    const minuteur = window.setTimeout(() => setRetenue(null), mouvementReduit() ? 0 : dureeMs);
    return () => window.clearTimeout(minuteur);
  }, [valeur, retenue, dureeMs]);

  return { rendu: valeur ?? retenue, sortie: valeur === null && retenue !== null };
}
