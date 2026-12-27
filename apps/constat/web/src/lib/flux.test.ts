import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AGENT_URL } from "@/lib/agent";
import { adresseDOnglet } from "./flux";

describe("adresse des flux d'un onglet", () => {
  // Bug attrapé : deux onglets partagent leurs connexions, ou un agent distant perd son adresse.
  it("donne à chaque onglet son nom, sur le même port, pour un agent du poste seulement", () => {
    expect(adresseDOnglet("http://localhost:2024", "a1")).toBe("http://onglet-a1.localhost:2024");
    expect(adresseDOnglet("http://127.0.0.1:5123", "b2")).toBe("http://onglet-b2.localhost:5123");
    expect(adresseDOnglet("https://agent.exemple.fr", "a1")).toBe("https://agent.exemple.fr");
  });
});

describe("vérification au démarrage", () => {
  beforeEach(() => vi.resetModules());
  afterEach(() => vi.unstubAllGlobals());

  /** L'adresse retenue par un onglet neuf quand seules les adresses `joignables` répondent. */
  async function retenue(
    joignables: (adresse: string) => boolean,
    panne: Error = new TypeError("Failed to fetch"),
  ): Promise<string> {
    const flux = await import("./flux");
    vi.stubGlobal("fetch", async (adresse: string) => {
      if (!joignables(adresse)) throw panne;
      return new Response("{}");
    });
    await flux.verifierAdresseDesFlux();
    return flux.adresseDesFlux();
  }

  it("garde le nom de l'onglet quand il mène à l'agent", async () => {
    expect(await retenue(() => true)).toMatch(/^http:\/\/onglet-[0-9a-f]{8}\.localhost:/);
  });

  // Bug attrapé : un système sans sous-noms de `localhost` n'a plus aucune conversation.
  it("revient à l'adresse commune quand elle seule répond", async () => {
    expect(await retenue((adresse) => adresse.startsWith(AGENT_URL))).toBe(AGENT_URL);
  });

  // Bug attrapé : sur un poste chargé, l'onglet perd son nom, et l'attente sans fin revient.
  it("garde le nom de l'onglet quand sa réponse tarde", async () => {
    const delai = new DOMException("signal timed out", "TimeoutError");
    expect(await retenue((adresse) => adresse.startsWith(AGENT_URL), delai)).toMatch(
      /^http:\/\/onglet-/,
    );
  });

  // Bug attrapé : un agent éteint au démarrage prive l'onglet de son nom jusqu'au rechargement.
  it("ne conclut rien d'un agent éteint", async () => {
    expect(await retenue(() => false)).toMatch(/^http:\/\/onglet-/);
  });
});
