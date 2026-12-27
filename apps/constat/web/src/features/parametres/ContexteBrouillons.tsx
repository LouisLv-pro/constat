import { createContext, useContext, useEffect, useLayoutEffect, useRef } from "react";
import type { DeclarationBrouillon, GardeBrouillons } from "./gardeBrouillons";

/** Contexte partagé entre la fenêtre Paramètres et les 8 rubriques gardées (spec 48). */
export const ContexteGardeBrouillons = createContext<GardeBrouillons | null>(null);

/**
 * Déclare l'état non enregistré d'une rubrique auprès de la fenêtre Paramètres.
 * Les fonctions `enregistrer` et `abandonner` sont lues par ref afin de garder toujours la
 * dernière fermeture sans relancer l'effet à chaque frappe.
 */
export function useDeclarerBrouillon(rubrique: string, declaration: DeclarationBrouillon): void {
  const garde = useContext(ContexteGardeBrouillons);
  const actionsRef = useRef({
    enregistrer: declaration.enregistrer,
    abandonner: declaration.abandonner,
  });

  useLayoutEffect(() => {
    actionsRef.current = {
      enregistrer: declaration.enregistrer,
      abandonner: declaration.abandonner,
    };
  });

  const modifie = declaration.modifie;

  useEffect(() => {
    if (!garde) return;
    garde.declarerBrouillon(rubrique, {
      modifie,
      enregistrer: () => actionsRef.current.enregistrer(),
      abandonner: () => actionsRef.current.abandonner?.(),
    });
  }, [garde, rubrique, modifie]);

  useEffect(() => {
    if (!garde) return;
    return () => {
      garde.declarerBrouillon(rubrique, {
        modifie: false,
        enregistrer: () => Promise.resolve(true),
      });
    };
  }, [garde, rubrique]);
}
