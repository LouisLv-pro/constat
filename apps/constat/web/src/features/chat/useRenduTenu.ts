import { useEffect, useState } from "react";

/** Ce que l'œil voit d'un sélecteur de la barre d'actions : son nom, et s'il est grisé. */
export interface RenduSelecteur {
  nom: string;
  grise: boolean;
}

const DELAI_MS = 400;
const derniersRendus = new Map<string, RenduSelecteur>();

/**
 * Spec 106 : ouvrir une conversation laisse son modèle inconnu le temps d'une lecture (une vingtaine de
 * millisecondes). Le sélecteur garde alors ce qu'il montrait, 400 ms au plus ; ensuite, il dit qu'il
 * attend. Seulement pour l'œil : le nom accessible et l'envoi suivent l'état réel.
 *
 * `rendu` vaut `null` tant que le fil n'est pas lu. Rend ce qu'il faut montrer, ou `null` si rien n'est à
 * garder.
 */
export function useRenduTenu(cle: string, rendu: RenduSelecteur | null): RenduSelecteur | null {
  const [tard, setTard] = useState(false);
  const nom = rendu?.nom ?? null;
  const grise = rendu?.grise ?? false;
  useEffect(() => {
    if (nom !== null) {
      derniersRendus.set(cle, { nom, grise });
      return;
    }
    const minuteur = setTimeout(() => setTard(true), DELAI_MS);
    return () => clearTimeout(minuteur);
  }, [cle, nom, grise]);
  if (rendu) return rendu;
  return tard ? null : (derniersRendus.get(cle) ?? null);
}
