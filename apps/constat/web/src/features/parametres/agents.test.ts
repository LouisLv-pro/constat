import { describe, expect, it } from "vitest";
import { basculerOutil, brouillonVide, OUTILS_AGENT, problemeAgent } from "./agents";

const valide = {
  ...brouillonVide(),
  nom: "analyste-sobre",
  description: "Analyse.",
  skill: "bilan",
};

describe("problemeAgent", () => {
  it("accepte un agent complet", () => {
    expect(problemeAgent(valide)).toBeNull();
  });

  // Bug attrapé : un nom invalide, un skill absent ou une liste vide partent à l'agent.
  it.each([
    ["nom invalide", { nom: "Analyste Sobre" }],
    ["description vide", { description: " " }],
    ["description trop longue", { description: "a".repeat(201) }],
    ["skill absent", { skill: "" }],
    ["aucun outil", { outils: [] }],
  ])("refuse : %s", (_cas, surcharge) => {
    expect(problemeAgent({ ...valide, ...surcharge })).not.toBeNull();
  });
});

describe("basculerOutil", () => {
  // Bug attrapé : l'ordre des outils change selon l'ordre des clics.
  it("garde l'ordre des outils", () => {
    expect(basculerOutil(["memoriser"], "interroger", true)).toEqual(["interroger", "memoriser"]);
    expect(basculerOutil(["interroger", "memoriser"], "interroger", false)).toEqual(["memoriser"]);
  });

  // Spec 92. Bug attrapé : `enregistrer` absent des outils à cocher : un agent créé dans l'interface
  // ne peut jamais l'avoir ; ou coché d'office dans un agent neuf.
  it("propose « enregistrer » après « memoriser », sans le cocher d'office", () => {
    expect(OUTILS_AGENT.map((o) => o.id as string)).toEqual([
      "interroger",
      "composer_support",
      "memoriser",
      "enregistrer",
    ]);
    expect(brouillonVide().outils).toEqual(["interroger"]);
  });
});
