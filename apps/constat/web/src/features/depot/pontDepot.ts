// Pont vers le champ fichier unique de la fenêtre (tenu par `DepotFenetre`) : un bouton ou une
// commande de la palette ouvre le sélecteur sans chercher un `input` dans le DOM, qui peut ne pas
// exister dans l'état courant de l'interface.
let ouverture: (() => void) | null = null;

/** Posée par `DepotFenetre` ; rend la fonction qui la retire. */
export function enregistrerOuvertureDepot(fonction: () => void): () => void {
  ouverture = fonction;
  return () => {
    if (ouverture === fonction) ouverture = null;
  };
}

// Spec 91 : la conversation ouverte reçoit les fichiers lâchés dans la fenêtre d'un projet.
let jonction: ((fichiers: File[]) => void) | null = null;

/** Posée par la conversation ; rend la fonction qui la retire. */
export function enregistrerJonction(fonction: (fichiers: File[]) => void): () => void {
  jonction = fonction;
  return () => {
    if (jonction === fonction) jonction = null;
  };
}

export function joindreAuMessage(fichiers: File[]): void {
  jonction?.(fichiers);
}

/** Ouvre le sélecteur de fichiers. Rend faux quand la fenêtre de dépôt n'est pas montée. */
export function ouvrirSelecteurDepot(): boolean {
  if (!ouverture) return false;
  ouverture();
  return true;
}
