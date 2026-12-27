import { useEffect, useState } from "react";
import { annonceDeChangement, creerStatutDiffere, type EtatAnnonce } from "./tour";

/** Statut qui n'apparaît qu'après 400 ms et reste au moins 400 ms (`creerStatutDiffere`). */
export function useStatutDiffere(brut: string | null): string | null {
  const [statut] = useState(creerStatutDiffere);
  // L'instant lu au rendu est celui du dernier réveil : le rendu reste pur.
  const [maintenant, setMaintenant] = useState(0);

  useEffect(() => {
    statut.definir(brut, performance.now());
    // Réveil au prochain changement d'affichage ; sans délai à attendre, au tour suivant.
    const minuteur = window.setTimeout(
      () => setMaintenant(performance.now()),
      statut.prochainReveil(performance.now()) ?? 0,
    );
    return () => window.clearTimeout(minuteur);
  }, [brut, statut]);

  return statut.visible(maintenant);
}

/**
 * Texte de la région `aria-live` : change seulement quand l'état change (spec 09), jamais à
 * chaque morceau de réponse. `n` change à chaque annonce, même de texte identique.
 */
export function useAnnonce(etat: EtatAnnonce): { texte: string; n: number } {
  const [precedent, setPrecedent] = useState(etat);
  const [annonce, setAnnonce] = useState({ texte: "", n: 0 });
  if (
    precedent.enCours !== etat.enCours ||
    precedent.statut !== etat.statut ||
    precedent.validation !== etat.validation ||
    precedent.erreur !== etat.erreur
  ) {
    setPrecedent(etat);
    const texte = annonceDeChangement(precedent, etat);
    if (texte) setAnnonce((a) => ({ texte, n: a.n + 1 }));
  }
  return annonce;
}
