import { describe, expect, it } from "vitest";
import { clesModeleManquantes, messageEchecAssistant } from "./cles";

const cles = (openrouter: boolean, deepseek: boolean) => [
  { nom: "OPENROUTER_API_KEY", role: "modèle", presente: openrouter },
  { nom: "DEEPSEEK_API_KEY", role: "modèle", presente: deepseek },
  { nom: "LANGSMITH_API_KEY", role: "traces", presente: false },
];

describe("clesModeleManquantes", () => {
  // Bug attrapé : une clé de traces absente est prise pour une clé de modèle manquante.
  it("ne compte que les clés de modèle absentes", () => {
    expect(clesModeleManquantes(cles(false, true))).toEqual(["OPENROUTER_API_KEY"]);
    expect(clesModeleManquantes(cles(true, true))).toEqual([]);
  });
});

describe("messageEchecAssistant", () => {
  // Bug attrapé : l'erreur reste générique et ne dit pas quelle clé ajouter.
  it("nomme la clé manquante", () => {
    expect(messageEchecAssistant(cles(false, true), new Error("401"))).toContain(
      "OPENROUTER_API_KEY",
    );
  });

  // Bug attrapé : une panne sans rapport avec les clés accuse le `.env`.
  it("ne parle pas de clé quand toutes sont posées", () => {
    expect(messageEchecAssistant(cles(true, true), new Error("délai"))).not.toContain("Clé");
  });
});
