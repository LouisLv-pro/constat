import { AIMessage, HumanMessage, ToolMessage, type BaseMessage } from "@langchain/core/messages";
import { describe, expect, it } from "vitest";
import {
  arretDe,
  arretsDuFil,
  arretsSous,
  garderArrets,
  sansArretsDepuis,
  type Arret,
} from "./arrets";

const h = (id: string) => new HumanMessage({ id, content: id });
const a = (id: string) => new AIMessage({ id, content: `réponse ${id}` });

/** Sous quel message chaque arrêt se montre. */
const places = (messages: BaseMessage[], arrets: Arret[]) =>
  messages.flatMap((m) => arretsSous(m, messages, arrets).map((arret) => [m.id, arret.texte]));

describe("où se dit un arrêt", () => {
  it("le texte retiré du fil reste après la question", () => {
    const arret = arretDe([h("h1"), a("a1")])!;
    expect(places([h("h1"), h("h2")], [arret])).toEqual([["h1", "réponse a1"]]);
  });

  // Bug attrapé : la question arrêtée puis remplacée, « Arrêté » passe sous la réponse d'avant.
  it("une question arrêtée puis remplacée ne laisse rien sous la réponse d'avant", () => {
    const arret = arretDe([h("h1"), a("a1"), h("h2")])!;
    expect(places([h("h1"), a("a1"), h("h2")], [arret])).toEqual([["h2", ""]]);
    expect(places([h("h1"), a("a1"), h("h2b"), a("a2b")], [arret])).toEqual([]);
  });

  // Bug attrapé : l'arrêt arrive quand le tour finit ; la réponse entière est dite arrêtée.
  it("une réponse finale restée dans le fil n'est pas dite arrêtée", () => {
    const messages = [h("h1"), a("a1")];
    expect(places(messages, [arretDe(messages)!])).toEqual([]);
  });

  it("un tour arrêté pendant un outil se dit sous son dernier message", () => {
    const appel = new AIMessage({
      id: "a1",
      content: "Je regarde.",
      tool_calls: [{ name: "interroger", args: {}, id: "appel" }],
    });
    const resultat = new ToolMessage({ id: "o1", content: "", tool_call_id: "appel" });
    expect(places([h("h1"), appel], [arretDe([h("h1"), appel])!])).toEqual([["a1", "Je regarde."]]);
    const arret = arretDe([h("h1"), appel, resultat])!;
    expect(places([h("h1"), appel, resultat], [arret])).toEqual([["o1", ""]]);
    expect(places([h("h1"), appel], [arret])).toEqual([["a1", ""]]);
  });
});

describe("sansArretsDepuis", () => {
  const messages = [h("h1"), a("a1"), h("h2"), h("h3")];
  const avant: Arret = { id: "coupee1", apres: "h1", texte: "Début" };
  const suivant: Arret = { id: "coupee3", apres: "h3", texte: "Autre" };

  // Bug attrapé : une question corrigée sous le même id garde « Arrêté » alors qu'elle a sa réponse.
  it("retire les arrêts de la cible et de ce qui la suit, garde ceux d'avant", () => {
    const cible: Arret = { id: "h2", apres: undefined, texte: "" };
    expect(sansArretsDepuis([avant, cible, suivant], messages, "h2")).toEqual([avant]);
  });

  it("ne retire rien pour une cible absente", () => {
    expect(sansArretsDepuis([avant, suivant], messages, "ailleurs")).toEqual([avant, suivant]);
  });
});

describe("arrêts gardés pour la session", () => {
  it("chaque fil retrouve les siens", () => {
    const arret: Arret = { id: "a1", apres: "h1", texte: "Début" };
    garderArrets("fil-un", [arret]);
    expect(arretsDuFil("fil-un")).toEqual([arret]);
    expect(arretsDuFil("fil-deux")).toEqual([]);
    expect(arretsDuFil(null)).toEqual([]);
  });
});
