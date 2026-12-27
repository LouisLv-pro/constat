import { describe, expect, it } from "vitest";
import { libelleRejets, notesDeRelecture } from "./relecture";

// Phrases écrites par agent/src/constat/relecture.py.
const SUR_CHEMIN =
  "Remarque sur sections[0].diapositives[1].titre écartée : nature « x » hors liste.";
const CHEMIN_ABSENT = "Remarque écartée : chemin conclusion[9] absent du support.";
const MAL_FORMEES = "3 remarques mal formées écartées.";
const AU_DELA = "4 remarques au-delà de 12 écartées.";
const TABLEAUX = "Tableaux réduits (plafond d'entrée de 9000 caractères) : a1 à 5 lignes.";
const ANNEXES = "Diapositives d'annexe omises (plafond d'entrée de 9000 caractères) : annexe 1.";

describe("rejets de la relecture (spec 52)", () => {
  it("compte chaque forme de remarque écartée du serveur, avec le N des phrases groupées", () => {
    // 1 + 1 + 3 + 4
    expect(libelleRejets([SUR_CHEMIN, CHEMIN_ABSENT, MAL_FORMEES, AU_DELA])).toBe(
      "9 remarques écartées par le contrôle",
    );
  });

  it("ne compte pas les notes de réduction comme des remarques écartées", () => {
    expect(libelleRejets([TABLEAUX, ANNEXES])).toBeNull();
    expect(libelleRejets([TABLEAUX, CHEMIN_ABSENT])).toBe("1 remarque écartée par le contrôle");
  });

  it("rend les réductions comme notes, jamais les remarques écartées", () => {
    expect(notesDeRelecture([SUR_CHEMIN, TABLEAUX, CHEMIN_ABSENT, ANNEXES, AU_DELA])).toEqual([
      TABLEAUX,
      ANNEXES,
    ]);
  });

  it("garde une phrase inconnue comme note plutôt que de la compter", () => {
    expect(notesDeRelecture(["Autre chose."])).toEqual(["Autre chose."]);
    expect(libelleRejets(["Autre chose."])).toBeNull();
  });
});
