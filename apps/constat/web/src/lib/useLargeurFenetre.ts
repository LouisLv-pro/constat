import { useSyncExternalStore } from "react";

function abonner(rappel: () => void): () => void {
  window.addEventListener("resize", rappel);
  return () => window.removeEventListener("resize", rappel);
}

/** Largeur de la fenêtre, relue à chaque redimensionnement (spec 49 : paliers de mise en page). */
export function useLargeurFenetre(): number {
  return useSyncExternalStore(
    abonner,
    () => window.innerWidth,
    () => 1440,
  );
}
