import { describe, expect, it } from "vitest";
import { cheminVoisin, cleDiapositive, indexDuChemin } from "./navigation";
import type { Diapositive } from "./types";

// Spec 77 : les diapositives dépliées d'une répétition partagent le chemin de la demande ; la
// navigation les distingue par leur rang.

function preuve(chemin: string, repetition?: number): Diapositive {
  return {
    gabarit: "preuve",
    chemin,
    titre: "Titre",
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe: false,
    polarite: null,
    mesure: null,
    graphiques: [],
    ...(repetition === undefined ? {} : { repetition, modalite: `M${repetition}` }),
  };
}

const DIAPOSITIVES = [
  preuve("sections[0].diapositives[0]"),
  preuve("sections[0].diapositives[1]", 0),
  preuve("sections[0].diapositives[1]", 1),
  preuve("sections[0].diapositives[1]", 2),
  preuve("sections[0].diapositives[2]"),
];

describe("navigation dans une diapositive répétée", () => {
  // Bug attrapé : trois diapositives au même chemin, la navigation reste sur la première.
  it("avance d'une modalité à la suivante puis à la diapositive d'après", () => {
    let courant: string | null = cleDiapositive(DIAPOSITIVES[0] as Diapositive);
    const vues: (string | null)[] = [];
    for (let k = 0; k < 4; k++) {
      courant = cheminVoisin(DIAPOSITIVES, courant, 1);
      vues.push(courant);
    }
    expect(vues).toEqual([
      "sections[0].diapositives[1]#0",
      "sections[0].diapositives[1]#1",
      "sections[0].diapositives[1]#2",
      "sections[0].diapositives[2]",
    ]);
  });

  it("retrouve la première modalité par le chemin de la demande", () => {
    expect(indexDuChemin(DIAPOSITIVES, "sections[0].diapositives[1]")).toBe(1);
    expect(indexDuChemin(DIAPOSITIVES, "sections[0].diapositives[1]#2")).toBe(3);
  });
});
