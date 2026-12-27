import { describe, expect, it } from "vitest";
import { etatDesEtapes } from "./suggestions";

// Spec 44 : état du dernier tour déduit de ses étapes d'outils (complète suggestions.test.ts).

describe("etatDesEtapes", () => {
  // Bug attrapé : un refus suivi d'une réussite propose encore « Réessayer ».
  it("un refus n'est sans suite que s'il est la dernière étape", () => {
    const refusPuisReussite = etatDesEtapes(
      [
        { nom: "interroger", etat: "refuse" },
        { nom: "interroger", etat: "reussi" },
      ],
      false,
    );
    expect(refusPuisReussite.refusSansSuite).toBe(false);
    expect(refusPuisReussite.aAnalyse).toBe(true);

    expect(etatDesEtapes([{ nom: "interroger", etat: "refuse" }], false).refusSansSuite).toBe(true);
  });

  // Bug attrapé : les réserves d'une ancienne requête déclenchent « Voir l'avertissement ».
  it("seule la dernière requête réussie porte l'avertissement", () => {
    const etat = etatDesEtapes(
      [
        { nom: "interroger", etat: "reussi", avertissements: [{ classe: "demontre" }] },
        { nom: "interroger", etat: "reussi", avertissements: [] },
      ],
      false,
    );
    expect(etat.requeteAvecAvertissement).toBe(false);
  });

  // Bug attrapé : « à vérifier » proposé sans support.
  it("un support à vérifier exige un support composé", () => {
    expect(etatDesEtapes([], true).supportAVerifier).toBe(false);
    expect(etatDesEtapes([{ nom: "composer_support", etat: "reussi" }], true)).toMatchObject({
      aSupport: true,
      supportAVerifier: true,
    });
  });
});
