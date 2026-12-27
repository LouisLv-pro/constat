import { useEffect, useState } from "react";

const MAINTIEN_MS = 500;

/**
 * Spec 107 : rattaché à un fil, le flux rejoue ses tours passés, et la fin de chacun éteint l'indicateur
 * avant que le tour en cours le rallume. « Arrêter » clignotait, et son clic se perdait. Pendant un
 * rattachement (`rejoue`), une fin ne compte donc que si rien ne reprend dans la demi-seconde.
 *
 * Rend `enCours` tel quel dès qu'un tour est lancé ou arrêté d'ici.
 */
export function useTourStable(enCours: boolean, rejoue: boolean): boolean {
  const [tenu, setTenu] = useState(enCours);
  if (enCours && !tenu) setTenu(true);
  useEffect(() => {
    if (enCours || !tenu) return;
    const minuteur = window.setTimeout(() => setTenu(false), MAINTIEN_MS);
    return () => window.clearTimeout(minuteur);
  }, [enCours, tenu]);
  return enCours || (rejoue && tenu);
}
