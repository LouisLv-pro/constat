import { describe, expect, it } from "vitest";
import { SUPPORT_DEMO } from "./donnees";

// Spec 76 : la galerie montre une entrée par composition nouvelle (anneau, barres classées,
// aire), un anneau regroupé en « Autres » et une étiquette de part.

function graphiques(): Record<string, unknown>[] {
  return SUPPORT_DEMO.diapositives.flatMap((d) =>
    d.gabarit === "preuve" ? (d.graphiques as unknown as Record<string, unknown>[]) : [],
  );
}

describe("galerie de la spec 76", () => {
  it("a une entrée pour chacune des trois compositions nouvelles", () => {
    const compositions = graphiques().map((g) => g.composition);
    for (const nouvelle of ["anneau", "barres_classees", "aire"]) {
      expect(compositions, nouvelle).toContain(nouvelle);
    }
  });

  it("montre un anneau regroupé en « Autres » et une étiquette de part", () => {
    const anneaux = graphiques().filter((g) => g.composition === "anneau");
    const categories = anneaux.flatMap(
      (g) => (g.donnees as { categories?: string[] }).categories ?? [],
    );
    expect(categories).toContain("Autres");

    const etiquetes = graphiques().filter(
      (g) => typeof (g.encodage as { etiquette?: unknown }).etiquette === "string",
    );
    expect(etiquetes.length).toBeGreaterThanOrEqual(1);
    for (const g of etiquetes) {
      const donnees = g.donnees as { categories: string[]; etiquettes?: unknown[] };
      expect(donnees.etiquettes).toHaveLength(donnees.categories.length);
    }
  });
});
