import { describe, expect, it } from "vitest";
import { DECISIONS_JEV } from "./decisionsJev";

describe("décisions Jev de la rubrique Journal (specs 42 et 56)", () => {
  it("compte la composition d'un graphique avec un libellé français et son réglage", () => {
    const composition = DECISIONS_JEV.find((d) => d.cle === "composition");
    expect(composition).toEqual({
      cle: "composition",
      libelle: "Composition d'un graphique",
      portee: "Support",
      reglage: "CONSTAT_JEV_COMPOSITION",
    });
  });

  it("garde les décisions des specs 42, 56, 78, 92, 112 et 114, chacune une seule fois", () => {
    const cles = DECISIONS_JEV.map((d) => d.cle);
    expect(cles).toEqual([
      "nature",
      "a_enregistrer",
      "doublon",
      "skill",
      "trame",
      "sensible",
      "role",
      "additivite",
      "composition",
      "gabarit",
    ]);
    expect(new Set(DECISIONS_JEV.map((d) => d.reglage)).size).toBe(DECISIONS_JEV.length);
  });
});
