// Spec 67 : une surface ouverte ou fermée au clavier ne s'anime pas. Le dernier geste (touche ou
// pointeur) est noté avant que React ne traite l'événement (écoute en capture sur `window`).

let clavier = false;
let ecoute = false;

function suivre() {
  if (ecoute || typeof window === "undefined") return;
  ecoute = true;
  window.addEventListener("keydown", () => (clavier = true), { capture: true });
  window.addEventListener("pointerdown", () => (clavier = false), { capture: true });
}
suivre();

/** Vrai si le dernier geste de l'utilisateur est une touche (raccourci, Entrée, Échap). */
export function dernierGesteAuClavier(): boolean {
  return clavier;
}
