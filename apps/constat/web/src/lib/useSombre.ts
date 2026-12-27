import { useSyncExternalStore } from "react";

function suivre(rappel: () => void): () => void {
  const observateur = new MutationObserver(rappel);
  observateur.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observateur.disconnect();
}

/**
 * Le thème appliqué est-il sombre ? Lu sur la classe `dark` de `<html>`, que posent le réglage
 * d'apparence et le système (`lib/theme`) : pour ce qui a besoin de la valeur, pas de la classe.
 */
export function useSombre(): boolean {
  return useSyncExternalStore(suivre, () => document.documentElement.classList.contains("dark"));
}
