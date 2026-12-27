// Spec 36 : avertissement d'un projet très large quand toutes les colonnes ne tiennent pas dans la tête.

/**
 * Rend le message d'avertissement de la spec 36 quand au moins une colonne n'est pas listée dans
 * la tête du projet ; `null` sinon (`<= 0` ou valeur non finie).
 */
export function avertissementColonnesNonListees(nonListees: number): string | null {
  if (!Number.isFinite(nonListees) || nonListees <= 0) return null;
  const compte = Math.floor(nonListees);
  if (compte <= 0) return null;
  if (compte === 1) {
    return "Ce projet dépasse ce que le modèle peut lire d'un coup : 1 colonne ne lui est pas montrée.";
  }
  return `Ce projet dépasse ce que le modèle peut lire d'un coup : ${compte} colonnes ne lui sont pas montrées.`;
}
