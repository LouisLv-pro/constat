import { describe, expect, it } from "vitest";
import { SUPPORT_DEMO } from "./donnees";

// Spec 77 : la galerie montre les quatre compositions nouvelles, une transformation et une
// diapositive répétée (une diapositive par modalité, au même chemin).

function preuves() {
  return SUPPORT_DEMO.diapositives.flatMap((d) => (d.gabarit === "preuve" ? [d] : []));
}

describe("galerie de la spec 77", () => {
  it("a une entrée pour chacune des quatre compositions nouvelles", () => {
    const compositions = preuves().flatMap((d) => d.graphiques.map((g) => g.composition));
    for (const nouvelle of ["pente", "carte_chaleur", "petits_multiples", "nuage"]) {
      expect(compositions, nouvelle).toContain(nouvelle);
    }
  });

  it("montre une transformation et une répétition qui partage son chemin", () => {
    expect(preuves().some((d) => d.graphiques.some((g) => g.transformation === "top_n"))).toBe(
      true,
    );
    const repetees = preuves().filter((d) => typeof d.repetition === "number");
    expect(repetees.length).toBeGreaterThanOrEqual(2);
    expect(new Set(repetees.map((d) => d.chemin)).size).toBe(1);
    expect(new Set(repetees.map((d) => d.modalite)).size).toBe(repetees.length);
    expect(SUPPORT_DEMO.format).toBe(2);
  });
});
