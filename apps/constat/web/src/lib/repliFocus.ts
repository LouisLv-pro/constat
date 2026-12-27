/**
 * Reprend le focus quand une sortie de l'édition est refusée : le champ d'un texte en cours de frappe
 * se ferme à l'ouverture de la question.
 */
export const DIAPORAMA = 'aside[aria-label="Support"] [aria-roledescription="diaporama"]';

export interface DemandeFocus {
  /**
   * À la fin d'une attente : seulement si le focus n'est nulle part, l'utilisateur a pu aller écrire
   * ailleurs.
   */
  siLibre?: boolean;
}

/**
 * Donne le focus à la saisie du message, curseur à la fin : après un geste qui change de conversation
 * ou ferme un contrôle. À l'image suivante, quand le champ est actif et qu'une fenêtre qui se ferme
 * (palette) a relâché le sien.
 */
export function focaliserSaisie({ siLibre = false }: DemandeFocus = {}): void {
  window.requestAnimationFrame(() => {
    const actif = document.activeElement;
    if (siLibre && actif !== null && actif !== document.body) return;
    // La barre superposée recouvre la saisie : elle garde le focus, et Échap la replie.
    if (actif?.closest("[data-barre-superposee]")) return;
    const champ = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Message"]');
    // Déjà dans le champ : l'utilisateur écrit ou a sélectionné, son curseur ne bouge pas.
    if (!champ || champ === actif) return;
    champ.focus();
    champ.setSelectionRange(champ.value.length, champ.value.length);
  });
}

/**
 * Un panneau qui se ferme emporte le bouton qui avait le focus : il va à la ligne de la barre qui
 * l'avait ouvert, sinon à la saisie.
 */
export function focaliserLigne(id: string | undefined): void {
  window.requestAnimationFrame(() => {
    const ligne = [...document.querySelectorAll<HTMLElement>("[data-ligne]")].find(
      (l) => l.dataset.ligne === id && l.getClientRects().length > 0,
    );
    if (ligne) ligne.focus();
    else focaliserSaisie();
  });
}

/**
 * Où va le focus quand une ligne de la barre s'en va (suppression, archivage). À appeler tant que
 * la ligne qui contient `element` est dans la page ; la fonction rendue donne le focus une fois la
 * ligne partie : à la même ligne si elle a seulement changé de place, sinon à sa voisine, sinon au
 * titre du groupe. `null` hors d'une ligne de la barre.
 */
export function repliDuFocus(element: Element | null): (() => void) | null {
  const ligne = element?.closest<HTMLElement>("li[data-id]");
  const groupe = ligne?.closest("[data-groupe]");
  if (!ligne || !groupe) return null;
  const boutons = () => [...groupe.querySelectorAll<HTMLElement>("[data-ligne]")];
  const avant = boutons();
  const rang = avant.findIndex((b) => ligne.contains(b));
  const voisine = avant[rang + 1] ?? avant[rang - 1];
  return () => {
    const cible =
      boutons().find((b) => b.dataset.ligne === ligne.dataset.id) ??
      (voisine?.isConnected ? voisine : groupe.querySelector<HTMLElement>("[data-titre-groupe]"));
    cible?.focus();
  };
}
