import { describe, expect, it } from "vitest";
import {
  cheminCorrespondant,
  cheminVoisin,
  indexDuChemin,
  numeroDeSection,
  titresDeSection,
} from "./navigation";
import type { Diapositive } from "./types";

function preuve(chemin: string): Diapositive {
  return {
    gabarit: "preuve",
    chemin,
    titre: "t",
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe: false,
    polarite: null,
    mesure: null,
    graphiques: [],
  };
}

const DIAPOS: Diapositive[] = [
  { gabarit: "couverture", chemin: "couverture" },
  { gabarit: "sommaire", chemin: "sommaire", sections: ["Ventes", "Coûts"] },
  { gabarit: "intercalaire", chemin: "sections[0]", titre: "Ventes" },
  preuve("sections[0].diapositives[0]"),
  preuve("sections[0].diapositives[1]"),
  { gabarit: "intercalaire", chemin: "sections[1]", titre: "Coûts" },
  preuve("sections[1].diapositives[0]"),
  { gabarit: "conclusion", chemin: "conclusion", actions: [] },
];

describe("navigation par chemin", () => {
  it("trouve l'index d'un chemin, -1 s'il est absent", () => {
    expect(indexDuChemin(DIAPOS, "sections[1]")).toBe(5);
    expect(indexDuChemin(DIAPOS, "sections[9]")).toBe(-1);
    expect(indexDuChemin(DIAPOS, null)).toBe(-1);
  });

  it("avance et recule, borné au début et à la fin", () => {
    expect(cheminVoisin(DIAPOS, "couverture", 1)).toBe("sommaire");
    expect(cheminVoisin(DIAPOS, "couverture", -1)).toBe("couverture");
    expect(cheminVoisin(DIAPOS, "conclusion", 1)).toBe("conclusion");
    expect(cheminVoisin(DIAPOS, "sections[0].diapositives[1]", -1)).toBe(
      "sections[0].diapositives[0]",
    );
  });

  it("part du début quand le chemin courant n'existe pas", () => {
    expect(cheminVoisin(DIAPOS, "disparu", 1)).toBe("sommaire");
    expect(cheminVoisin([], "x", 1)).toBeNull();
  });

  it("synchronise une autre version : même chemin, sinon le parent le plus proche, sinon la première", () => {
    expect(cheminCorrespondant(DIAPOS, "sections[0].diapositives[1]")).toBe(
      "sections[0].diapositives[1]",
    );
    expect(cheminCorrespondant(DIAPOS, "sections[1].diapositives[3]")).toBe("sections[1]");
    expect(cheminCorrespondant(DIAPOS, "sections[0].diapositives[0].graphiques[1]")).toBe(
      "sections[0].diapositives[0]",
    );
    expect(cheminCorrespondant(DIAPOS, "sections[7].diapositives[0]")).toBe("couverture");
  });

  it("numérote les sections à partir de 1 et nomme la section de chaque diapositive", () => {
    expect(numeroDeSection("sections[1]")).toBe(2);
    expect(numeroDeSection("conclusion")).toBeNull();
    const titres = titresDeSection(DIAPOS);
    expect(titres.get("sections[0].diapositives[1]")).toBe("Ventes");
    expect(titres.get("sections[1].diapositives[0]")).toBe("Coûts");
    expect(titres.has("couverture")).toBe(false);
  });
});
