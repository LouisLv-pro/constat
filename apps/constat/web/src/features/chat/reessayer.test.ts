import { describe, expect, it } from "vitest";
import { entreeReessayer } from "./reessayer";

describe("entreeReessayer", () => {
  // Bug attrapé : « Réessayer » renvoie le message de l'utilisateur, qui apparaît deux fois.
  it("n'a pas de clé messages", () => {
    expect("messages" in entreeReessayer("ventes", null)).toBe(false);
  });

  // Bug attrapé : le tour réessayé perd le projet ou l'agent choisi.
  it("garde le projet et l'agent de l'envoi ordinaire", () => {
    expect(entreeReessayer("ventes", "analyste-fin")).toEqual({
      projet: "ventes",
      agent_utilisateur: "analyste-fin",
    });
    expect(entreeReessayer("ventes", null).agent_utilisateur).toBeNull();
  });
});
