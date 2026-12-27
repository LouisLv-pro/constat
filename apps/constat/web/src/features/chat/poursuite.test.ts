import { AIMessage, HumanMessage } from "@langchain/core/messages";
import { describe, expect, it } from "vitest";

// Spec 09, « Budget du fil atteint » et rappel du dernier message : fonctions pures.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/poursuite.ts` :
// - `derniereQuestion(messages)` : texte du dernier message de l'utilisateur du fil, ou `null` ;
//   sert aussi au rappel (flèche haut) et à « Réessayer » ;
// - `budgetAtteint({ tokens, budget })` : vrai quand `tokens >= budget` ; faux sans budget connu
//   (fil plus ancien) ;
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface ModulePoursuite {
  derniereQuestion: (messages: (HumanMessage | AIMessage)[]) => string | null;
  budgetAtteint: (etat: { tokens?: number; budget?: number }) => boolean;
}

const CHEMIN = "./poursuite";

async function charger(): Promise<ModulePoursuite> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModulePoursuite;
}

describe("derniereQuestion", () => {
  // Bug attrapé : le rappel reprend la réponse de l'agent, ou la première question du fil.
  it("rend le dernier message de l'utilisateur, pas celui de l'agent", async () => {
    const { derniereQuestion } = await charger();

    expect(
      derniereQuestion([
        new HumanMessage("CA par ville ?"),
        new AIMessage("Voici le CA par ville."),
        new HumanMessage("Et par trimestre ?"),
        new AIMessage("Voici le CA par trimestre."),
      ]),
    ).toBe("Et par trimestre ?");
  });

  // Bug attrapé : les retours à la ligne d'un message de plusieurs lignes sont perdus.
  it("garde les retours à la ligne du message", async () => {
    const { derniereQuestion } = await charger();

    expect(derniereQuestion([new HumanMessage("ligne un\nligne deux")])).toBe(
      "ligne un\nligne deux",
    );
  });

  // Bug attrapé : un fil sans message de l'utilisateur donne « undefined » ou lève.
  it("rend null pour un fil vide ou sans message de l'utilisateur", async () => {
    const { derniereQuestion } = await charger();

    expect(derniereQuestion([])).toBeNull();
    expect(derniereQuestion([new AIMessage("Bonjour.")])).toBeNull();
  });
});

describe("budgetAtteint", () => {
  // Bug attrapé : la borne est exclusive (le fil à 100 % n'offre pas de poursuite).
  it("est vrai quand les tokens atteignent ou dépassent le budget", async () => {
    const { budgetAtteint } = await charger();

    expect(budgetAtteint({ tokens: 1000, budget: 1000 })).toBe(true);
    expect(budgetAtteint({ tokens: 1200, budget: 1000 })).toBe(true);
  });

  it("est faux sous le budget", async () => {
    const { budgetAtteint } = await charger();

    expect(budgetAtteint({ tokens: 999, budget: 1000 })).toBe(false);
  });

  // Bug attrapé : un fil ancien (sans budget dans l'état) est dit « budget atteint » (0 >= 0).
  it("est faux quand le budget est inconnu", async () => {
    const { budgetAtteint } = await charger();

    expect(budgetAtteint({ tokens: 500 })).toBe(false);
    expect(budgetAtteint({})).toBe(false);
    expect(budgetAtteint({ tokens: 0, budget: 0 })).toBe(false);
  });
});
