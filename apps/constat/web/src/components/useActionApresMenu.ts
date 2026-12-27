import { useCallback, useRef } from "react";

/**
 * Une boîte ouverte pendant la fermeture d'un menu Radix se referme ou perd le focus (le menu
 * rend `pointer-events: none` au body puis reprend le focus). L'action choisie dans le menu est
 * donc retenue par `apres`, puis lancée par `surFermeture` une fois le menu fermé, le focus
 * rendu au déclencheur : la boîte retient ainsi un élément d'origine utile.
 */
export function useActionApresMenu() {
  const suite = useRef<(() => void) | null>(null);
  const bouton = useRef<HTMLButtonElement | null>(null);
  /** Ref à poser sur le bouton qui ouvre le menu. */
  const declencheur = useCallback((element: HTMLButtonElement | null) => {
    bouton.current = element;
  }, []);
  /** Dans `onSelect` d'un item : retient l'action à lancer après la fermeture. */
  const apres = useCallback((action: () => void) => {
    suite.current = action;
  }, []);
  /** Dans `onCloseAutoFocus` du contenu du menu. Rend vrai si une action a été lancée. */
  const surFermeture = useCallback((event: Event): boolean => {
    const action = suite.current;
    if (!action) return false;
    suite.current = null;
    event.preventDefault();
    bouton.current?.focus();
    action();
    return true;
  }, []);
  return { declencheur, apres, surFermeture };
}
