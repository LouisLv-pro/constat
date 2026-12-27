import { describe, expect, it } from "vitest";
import { creerCompteurSurvol, peutDeposer } from "./gardeDepot";

describe("peutDeposer", () => {
  it("refuse pendant un dépôt en cours", () => {
    expect(peutDeposer({ occupe: true, dialogueOuvert: false })).toBe(false);
  });
  it("refuse derrière une boîte de dialogue ouverte", () => {
    expect(peutDeposer({ occupe: false, dialogueOuvert: true })).toBe(false);
  });
  it("accepte sinon", () => {
    expect(peutDeposer({ occupe: false, dialogueOuvert: false })).toBe(true);
  });
});

describe("compteur de survol", () => {
  it("ne finit le survol qu'à la dernière sortie d'éléments imbriqués", () => {
    const c = creerCompteurSurvol();
    c.entrer();
    c.entrer();
    expect(c.sortir(false)).toBe(false);
    expect(c.sortir(false)).toBe(true);
  });

  it("finit le survol à la sortie de la fenêtre même si le compte a dérivé", () => {
    const c = creerCompteurSurvol();
    c.entrer();
    c.entrer();
    c.entrer();
    expect(c.sortir(true)).toBe(true);
    // Le compte est remis à zéro : le survol suivant repart propre.
    c.entrer();
    expect(c.sortir(false)).toBe(true);
  });

  it("ne descend pas sous zéro après une sortie sans entrée", () => {
    const c = creerCompteurSurvol();
    expect(c.sortir(false)).toBe(true);
    c.entrer();
    expect(c.sortir(false)).toBe(true);
  });
});
