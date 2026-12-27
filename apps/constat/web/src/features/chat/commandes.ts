// Complétion de `/` dans la saisie (spec 18) : fonctions pures, sans React.

export interface SkillCommande {
  nom: string;
  description: string;
}

const COMMANDE_EN_COURS = /^\/([a-z0-9-]*)$/;

/** Suite tapée après le `/` de tête, ou `null` quand la liste ne doit pas s'ouvrir. */
export function requeteCommande(texte: string): string | null {
  const trouve = COMMANDE_EN_COURS.exec(texte);
  return trouve ? (trouve[1] ?? "") : null;
}

/** Skills dont le nom commence par la suite tapée (la description n'entre pas dans le filtre). */
export function filtrerSkills<S extends SkillCommande>(skills: S[], requete: string): S[] {
  return skills.filter((s) => s.nom.startsWith(requete));
}

/** Texte de la saisie après le choix : `/nom ` remplace la suite tapée. */
export function insererCommande(_texte: string, nom: string): string {
  return `/${nom} `;
}
