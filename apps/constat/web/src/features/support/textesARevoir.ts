// Spec 14 : textes que le rejeu n'a pas pu vérifier contre les nouvelles analyses. Logique pure :
// le composant ne fait que lier ces fonctions à des champs.

export interface TexteARevoir {
  chemin: string;
  texte: string;
  /** Nombres du texte qui ne se retrouvent plus dans les analyses (absent pour une entrée de sens seule). */
  nombres?: (string | number)[];
  /** Raison d'arrêt pour un texte dont le sens ne tient plus après rejeu (spec 31). */
  raison?: "sens";
  /** Constat(s) de sens séparés par des retours à la ligne (spec 31). */
  constat?: string;
  /** Texte proposé par le rejeu quand la cellule unique a changé (spec 29). */
  proposition?: string;
}

/** Un champ par texte, prérempli par le texte à revoir. */
export function champsInitiaux(textes: TexteARevoir[]): Record<string, string> {
  return Object.fromEntries(textes.map((t) => [t.chemin, t.texte]));
}

/**
 * Les seuls textes réécrits, `{ chemin: texte }`. Un texte intact envoyé en correction serait
 * marqué « saisi » et ne serait plus bloqué (décision 0006). Un chemin hors liste est ignoré.
 */
export function corrections(
  textes: TexteARevoir[],
  saisies: Record<string, string>,
): Record<string, string> {
  const resultat: Record<string, string> = {};
  for (const { chemin, texte } of textes) {
    const saisi = saisies[chemin];
    if (saisi !== undefined && saisi !== texte) resultat[chemin] = saisi;
  }
  return resultat;
}

/**
 * Remplit le champ du texte avec sa proposition (sans modifier `saisies` en place, ni rien envoyer
 * seul). Sans proposition, rend `saisies` tel quel.
 */
export function reprendre(
  saisies: Record<string, string>,
  texte: TexteARevoir,
): Record<string, string> {
  if (!texte.proposition) return saisies;
  return { ...saisies, [texte.chemin]: texte.proposition };
}
