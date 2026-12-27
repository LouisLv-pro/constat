// Assemblage de classes sans fusion. Le `cn` du paquet `cn` (fusion à la tailwind-merge) ne
// connaît pas les tailles de DESIGN.md : il lit `text-display-lg` comme une couleur et l'efface
// devant `text-ink`. La visionneuse combine sans cesse taille et couleur : elle concatène.

/** Joint les classes données, en ignorant les valeurs fausses. */
export function cn(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}
