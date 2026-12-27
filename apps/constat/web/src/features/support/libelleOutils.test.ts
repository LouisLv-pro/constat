import { describe, expect, it } from "vitest";
import { libelleOutils } from "./preuves";

// Spec 55 : la provenance d'un support nomme DuckDB et le moteur de rendu de constat
// (`provenance.outils` vaut `{duckdb, rendu}`, plus de kit-charts).

describe("libelleOutils", () => {
  it("nomme DuckDB et constat avec leurs versions", () => {
    expect(libelleOutils({ duckdb: "1.2.0", rendu: "0.4.0" })).toBe("DuckDB 1.2.0 · constat 0.4.0");
  });

  // Bug attrapé : la fiche d'une version publiée avant la spec 55 (`kit_charts`, sans `rendu`)
  // fait planter l'onglet Preuves.
  it("nomme constat sans version pour une fiche de l'ancien moteur", () => {
    const ancienne = { duckdb: "1.2.0", kit_charts: "0.4.0" } as unknown as Parameters<
      typeof libelleOutils
    >[0];
    expect(libelleOutils(ancienne)).toBe("DuckDB 1.2.0 · constat");
  });

  // Bug attrapé : « constat constat 0.4.0 » quand l'agent rend déjà le nom avec la version.
  it("ne répète pas le nom quand la version le porte déjà", () => {
    expect(libelleOutils({ duckdb: "1.2.0", rendu: "constat 0.4.0" })).toBe(
      "DuckDB 1.2.0 · constat 0.4.0",
    );
  });
});
