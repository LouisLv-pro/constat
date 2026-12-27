// Spec 41 : logique pure de la rubrique « Contexte » (barres de taille par section face au budget).

export interface EntreeBarreContexte {
  nom: string;
  caracteres: number;
  budget: number;
}

export interface BarreContexte extends EntreeBarreContexte {
  /** Largeur de la barre entre 0 et 1 (`caracteres / budget` borné à 1). */
  part: number;
  /** Vrai quand la section dépasse son budget (`caracteres > budget`). */
  depasse: boolean;
}

/**
 * Calcule une barre par section de la tête, dans l'ordre reçu.
 * Garde une part finie même quand le budget est nul.
 */
export function barresContexte(sections: readonly EntreeBarreContexte[]): BarreContexte[] {
  return sections.map((section) => {
    const caracteres = Number.isFinite(section.caracteres) ? Math.max(0, section.caracteres) : 0;
    const budget = Number.isFinite(section.budget) ? Math.max(0, section.budget) : 0;
    const part = budget > 0 ? Math.min(1, caracteres / budget) : caracteres > 0 ? 1 : 0;
    return {
      ...section,
      part,
      depasse: caracteres > budget,
    };
  });
}
