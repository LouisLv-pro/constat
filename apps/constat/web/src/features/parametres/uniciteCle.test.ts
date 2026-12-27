import { describe, expect, it } from "vitest";
import { uniciteDeLaCle } from "./contratEnrichi";

describe("uniciteDeLaCle", () => {
  it("rend l'unicité du profil quand la clé du brouillon est la clé enregistrée", () => {
    expect(uniciteDeLaCle(["date", "entrepot"], ["date", "entrepot"], true)).toBe("unique");
    expect(uniciteDeLaCle(["date", "entrepot"], ["date", "entrepot"], false)).toBe("non_unique");
  });

  it("ne dit rien d'une clé vide", () => {
    expect(uniciteDeLaCle([], ["date"], false)).toBeNull();
  });

  it("demande une vérification quand le brouillon change la clé ou son ordre", () => {
    expect(uniciteDeLaCle(["date"], ["date", "entrepot"], true)).toBe("a_verifier");
    expect(uniciteDeLaCle(["entrepot", "date"], ["date", "entrepot"], true)).toBe("a_verifier");
  });
});
