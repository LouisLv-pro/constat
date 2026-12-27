import { describe, expect, it } from "vitest";
import { bandeauRelais, liensDeRelais, texteBudgetFil } from "./compaction";
import { budgetAtteint } from "./poursuite";

// Spec 54, fil mêlé : un coût connu mais des tokens d'un modèle sans prix. Le serveur s'arrête
// aussi quand `tokens_sans_prix` atteint le budget en tokens.
const mele = (sansPrix: number) => ({
  entree: 0,
  cache_lu: 0,
  cache_ecrit: 0,
  sortie: 0,
  cout: 0.42,
  origine: "estime" as const,
  tokens_sans_prix: sansPrix,
});

describe("budgetAtteint, fil mêlé", () => {
  it("est vrai quand les tokens sans prix atteignent le budget en tokens, coût sous le budget", () => {
    expect(budgetAtteint({ tokens: 5000, budget: 1000, usage: mele(1000), budgetCout: 2 })).toBe(
      true,
    );
  });

  it("est faux sous le budget en tokens, ou sans tokens sans prix", () => {
    expect(budgetAtteint({ tokens: 5000, budget: 1000, usage: mele(999), budgetCout: 2 })).toBe(
      false,
    );
    expect(
      budgetAtteint({
        tokens: 5000,
        budget: 1000,
        usage: { cout: 0.42, origine: "estime" },
        budgetCout: 2,
      }),
    ).toBe(false);
  });
});

describe("bandeauRelais, fil mêlé", () => {
  const base = { cout: 0.42, origineCout: "estime" as const, budgetCout: 2, budgetTokens: 1000 };

  it("passe en budget proche à 90 % des tokens sans prix, atteint à 100 %", () => {
    expect(bandeauRelais({ ...base, tokensSansPrix: 900 })?.motif).toBe("budget_proche");
    expect(bandeauRelais({ ...base, tokensSansPrix: 1000 })?.motif).toBe("budget_atteint");
  });

  it("reste muet sous 90 %", () => {
    expect(bandeauRelais({ ...base, tokensSansPrix: 899 })).toBeNull();
  });
});

describe("texteBudgetFil, fil mêlé", () => {
  const plat = (t: string) => t.replace(/\s/g, " ");

  it("ajoute les tokens sans prix à côté du coût quand ils sont positifs", () => {
    const texte = texteBudgetFil({ usage: mele(12_000), budgetCout: 2, tokens: 20_000 });
    expect(plat(texte)).toBe("0,42 $ sur 2 $, et 12 000 tokens sans prix");
  });

  it("n'ajoute rien à zéro ou sans la clé", () => {
    expect(texteBudgetFil({ usage: mele(0), budgetCout: 2, tokens: 10 })).toBe("0,42 $ sur 2 $");
  });
});

describe("liensDeRelais, titres déjà préfixés", () => {
  it("ne répète pas « Suite de » dans le lien précédent, et garde le titre dans le suivant", () => {
    const fils = [
      { id: "a", titre: "Suite de Bilan" },
      { id: "b", titre: "Suite de Suite de Bilan", suite_de: "a" },
    ];
    expect(liensDeRelais({ id: "b", suite_de: "a" }, fils).precedent?.libelle).toBe(
      "Suite de Bilan",
    );
    expect(liensDeRelais({ id: "a" }, fils).suivants[0]?.libelle).toBe(
      "Poursuivie dans Suite de Suite de Bilan",
    );
  });

  it("préfixe toujours un titre ordinaire", () => {
    const fils = [{ id: "a", titre: "Bilan" }];
    expect(liensDeRelais({ id: "b", suite_de: "a" }, fils).precedent?.libelle).toBe(
      "Suite de Bilan",
    );
  });
});
