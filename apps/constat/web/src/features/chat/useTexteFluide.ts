import { useEffect, useState } from "react";
import { creerTamponTexte } from "./fluxTour";

function mouvementReduit(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/**
 * Spec 83 : texte d'une réponse en cours, libéré image par image par le tampon (`fluxTour.ts`).
 * Hors flux ou sous `prefers-reduced-motion: reduce`, le texte est rendu tel quel. La préférence
 * est lue au rendu : le premier rendu suit déjà le réglage. Le texte déjà là au montage (reprise
 * d'un tour après une validation : le message complet redevient « en cours ») est montré tel
 * quel ; seule la suite passe par le tampon.
 */
export function useTexteFluide(texte: string, enCours: boolean): string {
  const actif = enCours && !mouvementReduit();
  const [tampon] = useState(() => creerTamponTexte(texte));
  const [montre, setMontre] = useState(texte);

  // Le texte reçu arrive au fil des rendus, sans relancer la boucle d'images.
  useEffect(() => {
    if (!actif) return;
    tampon.recevoir(texte, performance.now());
  }, [texte, actif, tampon]);

  // Une seule boucle d'images tant que le flux dure : seule la réponse en cours se rend.
  useEffect(() => {
    if (!actif) return;
    let annule = false;
    let image = 0;
    const boucle = () => {
      if (annule) return;
      const visible = tampon.avancer(performance.now());
      setMontre((precedent) => (precedent === visible ? precedent : visible));
      image = window.requestAnimationFrame(boucle);
    };
    image = window.requestAnimationFrame(boucle);
    return () => {
      annule = true;
      window.cancelAnimationFrame(image);
    };
  }, [actif, tampon]);

  if (!actif) return texte;
  return montre;
}
