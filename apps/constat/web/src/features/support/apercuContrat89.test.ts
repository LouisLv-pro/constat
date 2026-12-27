import { describe, expect, it } from "vitest";
import { apercuSousContrats } from "./editionEnCours";

// Spec 89, revue de sécurité : un aperçu de l'édition en cours est calculé sous les contrats du
// moment. Une colonne marquée sensible depuis doit être masquée : l'aperçu d'avant le changement
// n'est plus rendu, même s'il arrive après (demande partie avant le changement de contrat).

const avant = JSON.stringify([{ colonne: "salaire", sensible: false }]);
const apres = JSON.stringify([{ colonne: "salaire", sensible: true }]);
const apercuEnClair = { titre: "Salaire moyen : 3 412 €" };
const apercuMasque = { titre: "Salaire moyen : masqué" };

describe("apercuSousContrats", () => {
  it("rend l'aperçu demandé sous les contrats courants", () => {
    expect(apercuSousContrats({ valeur: apercuEnClair, contrats: avant }, avant)).toBe(
      apercuEnClair,
    );
  });

  it("cache un aperçu demandé sous d'anciens contrats, déjà là ou arrivé après", () => {
    // L'aperçu porte la signature de sa demande, pas celle du moment où il arrive.
    expect(apercuSousContrats({ valeur: apercuEnClair, contrats: avant }, apres)).toBeNull();
  });

  it("rend l'aperçu redemandé sous les nouveaux contrats", () => {
    expect(apercuSousContrats({ valeur: apercuMasque, contrats: apres }, apres)).toBe(apercuMasque);
  });

  it("ne rend rien sans aperçu (redemande refusée : le support relu s'affiche)", () => {
    expect(apercuSousContrats(null, apres)).toBeNull();
  });
});
