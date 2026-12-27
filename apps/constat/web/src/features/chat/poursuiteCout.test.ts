import { describe, expect, it } from "vitest";
import { budgetAtteint } from "./poursuite";

// Spec 54 : quand le coût du fil est connu, il décide seul du budget atteint.
describe("budgetAtteint par le coût", () => {
  it("est vrai quand le coût atteint le budget, même avec des tokens sous le budget", () => {
    expect(
      budgetAtteint({
        tokens: 10,
        budget: 1000,
        usage: { cout: 2, origine: "rapporte" },
        budgetCout: 2,
      }),
    ).toBe(true);
  });

  it("est faux quand le coût est sous le budget, même avec des tokens au-dessus", () => {
    expect(
      budgetAtteint({
        tokens: 5000,
        budget: 1000,
        usage: { cout: 0.5, origine: "estime" },
        budgetCout: 2,
      }),
    ).toBe(false);
  });

  it("est faux tant que le budget en coût n'est pas lu (undefined) avec un coût connu", () => {
    expect(
      budgetAtteint({
        tokens: 5000,
        budget: 1000,
        usage: { cout: 5, origine: "estime" },
        budgetCout: undefined,
      }),
    ).toBe(false);
  });

  it("retombe sur les tokens quand l'origine du coût est inconnue", () => {
    expect(
      budgetAtteint({
        tokens: 5000,
        budget: 1000,
        usage: { cout: 0, origine: "inconnu" },
        budgetCout: 2,
      }),
    ).toBe(true);
  });
});
