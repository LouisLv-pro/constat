import { describe, expect, it } from "vitest";
import { champsModifies, libelleCompletude } from "./donnees";

const contrat = {
  table: "ventes",
  titre: "",
  description: "",
  grain: "",
  proprietaire: "",
  origine: "",
  fraicheur: "",
  colonnes_retirees: [],
  colonnes: [
    {
      nom: "ville",
      libelle: "",
      description: "",
      role: "dimension",
      unite: "",
      agregation: "aucune",
      sensible: false,
    },
    {
      nom: "ca",
      libelle: "",
      description: "",
      role: "mesure",
      unite: "",
      agregation: "somme",
      sensible: false,
    },
  ],
};

describe("champsModifies", () => {
  it("ne signale rien pour un contrat identique (copie profonde)", () => {
    expect(champsModifies(contrat, structuredClone(contrat))).toEqual([]);
  });

  it("liste l'en-tête puis les champs de colonne modifiés, dans l'ordre des colonnes", () => {
    const apres = structuredClone(contrat);
    apres.titre = "Ventes mensuelles";
    apres.colonnes = apres.colonnes.map((c) =>
      c.nom === "ca" ? { ...c, libelle: "CA", sensible: true } : c,
    );

    expect(champsModifies(contrat, apres)).toEqual([
      "titre",
      "colonnes.ca.libelle",
      "colonnes.ca.sensible",
    ]);
  });
});

describe("libelleCompletude", () => {
  it("donne un pourcentage arrondi, de 0 à 100", () => {
    expect(libelleCompletude(0)).toMatch(/^0\s?%$/u);
    expect(libelleCompletude(2 / 3)).toMatch(/^67\s?%$/u);
    expect(libelleCompletude(1)).toMatch(/^100\s?%$/u);
  });
});
