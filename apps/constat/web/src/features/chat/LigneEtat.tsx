import { useEffect, useState } from "react";
import { texteChronometre } from "./fluxTour";

/**
 * Ligne d'état du tour avec son chronomètre (spec 83) : « Réflexion · 4 s », mis à jour chaque
 * seconde ici seulement, hors de toute région `aria-live` (l'annonce reste au texte d'attente).
 */
export function LigneEtat({ texte, debut }: { texte: string; debut: number }) {
  const [maintenant, setMaintenant] = useState(() => Date.now());

  useEffect(() => {
    const minuteur = window.setInterval(() => setMaintenant(Date.now()), 1000);
    return () => window.clearInterval(minuteur);
  }, []);

  return (
    <span className="text-body-sm text-mute tabular-nums">
      {texteChronometre(texte, debut, maintenant)}
    </span>
  );
}
