import { describe, expect, it } from "vitest";
import { agentChange, agentDeReponse, agentDuFil } from "./agents";

describe("agentDuFil", () => {
  // Bug attrapé : un fil rouvert repart avec l'analyste, donc avec tous les outils.
  it("prend le choix local s'il existe, sinon l'agent de l'état du fil", () => {
    const connus = ["lecteur", "bilan"];
    expect(agentDuFil(undefined, "lecteur", connus)).toEqual({ agent: "lecteur", disparu: null });
    expect(agentDuFil("bilan", "lecteur", connus)).toEqual({ agent: "bilan", disparu: null });
    expect(agentDuFil(null, "lecteur", connus)).toEqual({ agent: null, disparu: null });
    expect(agentDuFil(undefined, undefined, connus)).toEqual({ agent: null, disparu: null });
  });

  // Bug attrapé : l'analyste prend la suite d'un agent supprimé sans que rien ne le dise.
  it("nomme l'agent disparu, et rend l'analyste", () => {
    expect(agentDuFil(undefined, "lecteur", [])).toEqual({ agent: null, disparu: "lecteur" });
  });

  // Bug attrapé : un message envoyé avant la lecture de la liste perd les limites de l'agent.
  it("ne conclut rien tant que la liste n'est pas lue", () => {
    expect(agentDuFil(undefined, "lecteur", null)).toEqual({ agent: "lecteur", disparu: null });
  });
});

describe("agentChange", () => {
  // Bug attrapé : la ligne « Agent changé » n'apparaît jamais, ou à chaque tour.
  it("signale un agent différent de celui du tour précédent", () => {
    const choisis = { 0: null, 1: "analyste-sobre", 2: "analyste-sobre" };
    expect(agentChange(1, choisis)).toBe(true);
    expect(agentChange(2, choisis)).toBe(false);
  });

  // Bug attrapé : un fil rouvert (choix des anciens tours inconnus) annonce un changement.
  it("ne signale rien sans les deux choix enregistrés, ni au premier tour", () => {
    expect(agentChange(1, { 1: "analyste-sobre" })).toBe(false);
    expect(agentChange(0, { 0: "analyste-sobre" })).toBe(false);
  });
});

describe("agentDeReponse", () => {
  // Bug attrapé : toutes les réponses portent le nom du dernier agent choisi.
  it("garde l'agent choisi pour chaque tour", () => {
    const choisis = { 0: "analyste-sobre", 1: null };
    expect(agentDeReponse(0, 2, choisis, null)).toBe("analyste-sobre");
    expect(agentDeReponse(1, 2, choisis, null)).toBeNull();
  });

  // Bug attrapé : un fil rouvert attribue l'agent courant à tous ses anciens tours.
  it("sans choix enregistré, l'état ne vaut que pour le dernier tour", () => {
    expect(agentDeReponse(0, 2, {}, "analyste-sobre")).toBeNull();
    expect(agentDeReponse(1, 2, {}, "analyste-sobre")).toBe("analyste-sobre");
  });

  it("ignore une réponse sans message de l'utilisateur avant elle", () => {
    expect(agentDeReponse(-1, 0, {}, "analyste-sobre")).toBeNull();
  });
});
