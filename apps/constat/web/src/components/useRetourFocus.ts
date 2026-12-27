import { useRef } from "react";

/**
 * Une boîte Radix sans déclencheur ne rend le focus à personne. À étaler sur son contenu : elle le
 * rend à l'élément qui l'avait à l'ouverture, ou au premier élément de `repli` (un sélecteur) s'il a
 * disparu. Un focus déjà posé ailleurs par l'action choisie est laissé.
 */
export function useRetourFocus(repli?: string) {
  const origine = useRef<Element | null>(null);
  return {
    onOpenAutoFocus: () => {
      origine.current = document.activeElement;
    },
    onCloseAutoFocus: (event: Event) => {
      event.preventDefault();
      if (document.activeElement !== document.body) return;
      const cible = origine.current?.isConnected
        ? origine.current
        : repli && document.querySelector(repli);
      if (cible instanceof HTMLElement) cible.focus();
    },
  };
}
