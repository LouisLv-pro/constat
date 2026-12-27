import { describe, expect, it } from "vitest";
import { estRaccourciParametres, regrouper, rubriqueInitiale } from "./rubriques";

const rubriques = [
  { id: "glossaire", libelle: "Glossaire métier", groupe: "Projet" },
  { id: "marque", libelle: "Marque", groupe: "Projet" },
  { id: "modele", libelle: "Modèle", groupe: "Harnais" },
  { id: "memoire", libelle: "Mémoire", groupe: "Projet" },
];

const touche = { key: ",", metaKey: false, ctrlKey: false, altKey: false, shiftKey: false };

describe("regrouper", () => {
  it("garde l'ordre de déclaration des groupes et des rubriques", () => {
    const groupes = regrouper(rubriques);
    expect(groupes.map((g) => g.groupe)).toEqual(["Projet", "Harnais"]);
    expect(groupes[0]?.rubriques.map((r) => r.id)).toEqual(["glossaire", "marque", "memoire"]);
  });
});

describe("rubriqueInitiale", () => {
  it("rouvre la rubrique retenue", () => {
    expect(rubriqueInitiale(rubriques, "marque")?.id).toBe("marque");
  });

  it("retombe sur la première rubrique si la retenue n'existe plus ou n'est pas connue", () => {
    expect(rubriqueInitiale(rubriques, "disparue")?.id).toBe("glossaire");
    expect(rubriqueInitiale(rubriques, null)?.id).toBe("glossaire");
  });
});

describe("estRaccourciParametres", () => {
  it("accepte ⌘, sur macOS et pas Ctrl+,", () => {
    expect(estRaccourciParametres({ ...touche, metaKey: true }, true)).toBe(true);
    expect(estRaccourciParametres({ ...touche, ctrlKey: true }, true)).toBe(false);
  });

  it("accepte Ctrl+, ailleurs et pas ⌘,", () => {
    expect(estRaccourciParametres({ ...touche, ctrlKey: true }, false)).toBe(true);
    expect(estRaccourciParametres({ ...touche, metaKey: true }, false)).toBe(false);
  });

  it("ignore la virgule seule et les autres combinaisons", () => {
    expect(estRaccourciParametres(touche, true)).toBe(false);
    expect(estRaccourciParametres({ ...touche, metaKey: true, shiftKey: true }, true)).toBe(false);
    expect(estRaccourciParametres({ ...touche, metaKey: true, key: ";" }, true)).toBe(false);
  });
});
