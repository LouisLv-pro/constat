import { useCallback, useLayoutEffect, useRef } from "react";

/**
 * Rend une fonction stable qui lit la dernière valeur reçue. Sert aux rappels recréés à chaque
 * rendu du parent : on les lit au moment de l'appel, sans relancer les effets ni les mémos.
 */
export function useDernier<T>(valeur: T): () => T {
  const ref = useRef(valeur);
  useLayoutEffect(() => {
    ref.current = valeur;
  });
  return useCallback(() => ref.current, []);
}
