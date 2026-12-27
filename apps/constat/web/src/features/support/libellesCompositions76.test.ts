import { describe, expect, it } from "vitest";
import { libelleComposition } from "./compositions";

// Spec 76 : chaque composition, dont les trois nouvelles, a un libellé français dans le menu de
// composition. `libelleComposition` rend le nom brut d'une composition inconnue : un libellé
// oublié se voit à ce que le nom revient tel quel.

const QUINZE: string[] = [
  "courbe",
  "barres",
  "barres_groupees",
  "barres_empilees",
  "chiffre_cle",
  "rangee_kpi",
  "contributions",
  "kpi_tendance",
  "barres_courbe",
  "cascade",
  "realise_objectif",
  "tableau",
  "anneau",
  "barres_classees",
  "aire",
];

describe("libellés des compositions de la spec 76", () => {
  it("nomme les trois compositions nouvelles en français", () => {
    expect(libelleComposition("anneau")).toBe("Anneau");
    expect(libelleComposition("barres_classees")).toBe("Barres classées");
    expect(libelleComposition("aire")).toBe("Aire");
  });

  it("donne à chacune des quinze compositions un libellé distinct de son nom", () => {
    const libelles = QUINZE.map((c) => libelleComposition(c));
    for (const [i, composition] of QUINZE.entries()) {
      expect(libelles[i], composition).not.toBe(composition);
      expect(libelles[i], composition).not.toMatch(/_/);
    }
    expect(new Set(libelles).size).toBe(QUINZE.length);
  });
});
