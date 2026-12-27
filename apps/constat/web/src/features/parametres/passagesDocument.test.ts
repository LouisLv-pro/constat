import { describe, expect, it } from "vitest";
import { libelleNumeros, sectionsDuDocument, visePassage } from "./passagesDocument";

const PASSAGES = [
  { n: 1, section: "Introduction" },
  { n: 2, section: "Résultats" },
  { n: 3, section: "Résultats" },
  { n: 4, section: "" },
  { n: 5, section: "Introduction" },
];

describe("passages d'un document (specs 35 et 51)", () => {
  it("regroupe les passages par section dans l'ordre du document", () => {
    expect(sectionsDuDocument(PASSAGES)).toEqual([
      { section: "Introduction", numeros: [1, 5] },
      { section: "Résultats", numeros: [2, 3] },
      { section: "", numeros: [4] },
    ]);
    expect(sectionsDuDocument([])).toEqual([]);
  });

  it("nomme les numéros au singulier et au pluriel", () => {
    expect(libelleNumeros([3])).toBe("passage 3");
    expect(libelleNumeros([3, 4])).toBe("passages 3 et 4");
    expect(libelleNumeros([3, 5, 9])).toBe("passages 3, 5 et 9");
    expect(libelleNumeros([])).toBe("");
  });

  it("retrouve la section du passage visé, ou dit qu'il n'existe plus", () => {
    expect(visePassage(PASSAGES, null)).toEqual({ etat: "aucun" });
    expect(visePassage(PASSAGES, 3)).toEqual({ etat: "trouve", passage: 3, section: "Résultats" });
    expect(visePassage(PASSAGES, 40)).toEqual({ etat: "absent", passage: 40 });
  });
});
