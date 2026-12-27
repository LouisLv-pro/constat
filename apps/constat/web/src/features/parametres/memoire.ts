/** Ce que devient la saisie de la mémoire quand le fichier a changé dessous. */
export interface SuiteMemoire {
  texte: string;
  /** `ajout` : des lignes ont rejoint la saisie. `conflit` : elle part d'un texte remplacé. */
  avis: "ajout" | "conflit" | null;
}

/** `ancienne` : la mémoire dont part `brouillon` ; `nouvelle` : celle que le serveur vient de rendre. */
export function suivreMemoire(ancienne: string, nouvelle: string, brouillon: string): SuiteMemoire {
  if (brouillon === ancienne) return { texte: nouvelle, avis: null };
  if (nouvelle === ancienne || nouvelle === brouillon) return { texte: brouillon, avis: null };
  // Comme `ajouter_note` : la dernière ligne est finie avant d'en ajouter une.
  const debut = finie(ancienne);
  if (!nouvelle.startsWith(debut)) return { texte: brouillon, avis: "conflit" };
  return { texte: finie(brouillon) + nouvelle.slice(debut.length), avis: "ajout" };
}

const finie = (texte: string) => (texte === "" || texte.endsWith("\n") ? texte : `${texte}\n`);
