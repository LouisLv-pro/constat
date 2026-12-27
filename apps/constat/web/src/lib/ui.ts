// Anneau de focus commun aux éléments interactifs qui ne passent pas par un composant shadcn.
export const focusRing =
  "outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50";

/**
 * L'aspect d'un bouton `disabled` pour un bouton en `aria-disabled`, qui garde le focus (spec 94).
 * L'appelant ignore le clic : le clavier l'envoie encore.
 */
export const inactif = "aria-disabled:pointer-events-none aria-disabled:opacity-50";

// Lien direct vers une rubrique des Paramètres (spec 13) : un bouton qui a l'air d'un lien.
export const lienRubrique = `rounded-sm text-link underline-offset-4 hover:underline ${focusRing}`;

/**
 * Spec 61 : déclencheur discret de la barre d'actions de la saisie (agent, modèle, réflexion).
 * Même hauteur (28 px) pour les trois ; sans bordure au repos, fond au survol.
 */
export const declencheurBarre =
  "h-7 min-w-0 shrink gap-1 rounded-sm border-transparent bg-transparent px-2 py-0 text-body-sm text-mute hover:bg-muted hover:text-ink aria-expanded:bg-muted aria-expanded:text-ink dark:bg-transparent dark:hover:bg-muted/50 [&>svg]:size-3.5";

/**
 * Spec 106 : un texte d'attente, visible après 400 ms seulement. Une lecture en prend une vingtaine : sans
 * ce délai, il clignote une image. Il est annoncé et prend sa place tout de suite.
 */
export const APPARAIT_TARD =
  "animate-in duration-150 fill-mode-both fade-in-0 delay-400 motion-reduce:animate-none";

/**
 * Assemble des classes sans les fusionner : `cn` (tailwind-merge) prend `text-body-sm` et
 * `text-ink`, deux tokens de DESIGN.md, pour deux classes de couleur et retire la première.
 */
export function classes(...valeurs: (string | false | undefined)[]): string {
  return valeurs.filter(Boolean).join(" ");
}

export function messageErreur(erreur: unknown): string {
  return erreur instanceof Error ? erreur.message : "Une erreur est survenue.";
}
