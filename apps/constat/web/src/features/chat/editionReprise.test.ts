import { describe, expect, it } from "vitest";
import { brouillonAGarder, planReessayer } from "./editionMessage";

describe("brouillonAGarder", () => {
  it("ne garde pas le texte d'une modification comme brouillon du fil", () => {
    expect(brouillonAGarder(true, "texte modifié")).toBeNull();
  });
  it("garde la saisie ordinaire", () => {
    expect(brouillonAGarder(false, "bonjour")).toBe("bonjour");
    expect(brouillonAGarder(false, "")).toBe("");
  });
});

describe("planReessayer", () => {
  it("rejoue sans message hors modification", () => {
    expect(planReessayer(null)).toEqual({ rejouer: true });
  });
  it("repart du même point de reprise avec le même texte après une modification", () => {
    expect(planReessayer({ point: "cp-3", tour: 2, texte: "nouvelle question" })).toEqual({
      rejouer: false,
      texte: "nouvelle question",
      fork: { point: "cp-3", tour: 2 },
    });
  });
});
