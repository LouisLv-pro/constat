// Aides DOM sur les boîtes de dialogue et menus rendus en portail (Radix).

/**
 * Une boîte de dialogue (modale ou alerte) est ouverte dans le document. La barre superposée
 * (petite largeur, `data-barre-superposee`) porte un rôle de dialogue pour les lecteurs d'écran
 * mais ne bloque pas les raccourcis : `⌘\` doit pouvoir la replier.
 */
export function dialogueOuvertDansDom(racine: ParentNode = document): boolean {
  return (
    racine.querySelector('[role="dialog"]:not([data-barre-superposee]), [role="alertdialog"]') !==
    null
  );
}

/**
 * Échap ferme d'abord ce qui est ouvert par-dessus : fenêtre, menu, liste, et la barre superposée quand
 * la touche en vient. À lire avant que la couche ne se ferme (phase de capture). Une couche qui part, ou
 * restée sous une zone `inert`, ne compte pas.
 */
export function echapDejaPris(cible: EventTarget | null, racine: ParentNode = document): boolean {
  if (cible instanceof Element && cible.closest("[data-barre-superposee]")) return true;
  const couches = racine.querySelectorAll(
    '[role="dialog"]:not([data-barre-superposee]), [role="alertdialog"], [role="menu"], [role="listbox"]',
  );
  return [...couches].some((c) => !c.closest('[inert], [data-state="closed"]'));
}

/**
 * Échap replie la barre superposée seulement s'il n'est pas déjà traité (`defaultPrevented`) et
 * s'il vient de la barre elle-même : un menu ou une boîte rendus en portail y remontent par
 * l'arbre React sans être dans son DOM.
 */
export function echapReplieBarre(evenement: {
  key: string;
  defaultPrevented: boolean;
  dansLaBarre: boolean;
  dePortail: boolean;
}): boolean {
  return (
    evenement.key === "Escape" &&
    !evenement.defaultPrevented &&
    evenement.dansLaBarre &&
    !evenement.dePortail
  );
}

/**
 * L'événement vient d'un portail ouvert (menu, boîte, liste déroulante, infobulle) : il ne doit
 * pas agir sur le reste de l'interface (Échap qui replie la barre latérale, par exemple).
 */
export function evenementDePortail(cible: EventTarget | null): boolean {
  if (!(cible instanceof Element)) return false;
  return (
    cible.closest(
      '[role="menu"], [role="dialog"]:not([data-barre-superposee]), [role="alertdialog"], [role="listbox"], [role="tooltip"], [data-radix-popper-content-wrapper]',
    ) !== null
  );
}
