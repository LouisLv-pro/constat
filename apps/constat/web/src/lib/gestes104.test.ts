import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  creerProjet,
  definirClient,
  definirEtatProjet,
  definirEtatSource,
  definirMemoire,
  listerModeles,
  ouvrirProjet,
  renommerProjet,
} from "@/lib/projets";

// Spec 104 : un geste de rangement n'attend pas la file, et une lecture n'attend que les écritures
// qui peuvent la concerner.

const { wait } = vi.hoisted(() => ({ wait: vi.fn() }));
vi.mock("@langchain/langgraph-sdk", () => ({
  Client: class {
    runs = { wait };
  },
}));

const requete = vi.fn();
const reponse = (status: number, resultat: unknown) =>
  new Response(JSON.stringify({ ok: true, erreur: null, resultat }), { status });

beforeEach(() => {
  definirClient(undefined);
  wait.mockReset().mockResolvedValue({ ok: true, erreur: null, resultat: "file" });
  requete.mockReset().mockImplementation(() => Promise.resolve(reponse(200, "route")));
  vi.stubGlobal("fetch", requete);
});

afterEach(() => {
  vi.useRealTimers();
  definirClient(undefined);
  vi.unstubAllGlobals();
});

describe("gestes hors de la file (spec 104)", () => {
  it("renomme et épingle par la route, sans lancer de run", async () => {
    await expect(renommerProjet("ventes", "Boutiques")).resolves.toBe("route");
    await expect(definirEtatProjet("ventes", { epingle: true })).resolves.toBe("route");
    expect(requete.mock.calls.map(([adresse]) => String(adresse).split("/constat/")[1])).toEqual([
      "projet/geste",
      "projet/geste",
    ]);
    expect(wait).not.toHaveBeenCalled();
  });

  it("archive une source par la file : le tour en cours peut l'interroger", async () => {
    await expect(definirEtatSource("ventes", "ventes", { archive: true })).resolves.toBe("file");
    expect(requete).not.toHaveBeenCalled();
  });

  it("repasse par la file quand l'agent ne connaît pas la route", async () => {
    requete.mockResolvedValue(new Response("Not Found", { status: 404 }));
    await expect(renommerProjet("ventes", "Boutiques")).resolves.toBe("file");
  });

  it("ne rejoue pas un geste dont la réponse s'est perdue", async () => {
    // Bug attrapé : un avis est noté deux fois, par la route puis par la file.
    requete.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(renommerProjet("ventes", "Boutiques")).rejects.toThrow("ne répond pas");
    expect(wait).not.toHaveBeenCalled();
  });

  it("ouvre un projet sans attendre l'écriture d'un autre, retenue par un tour", async () => {
    // Bug attrapé : un projet s'ouvre vide pendant dix-sept secondes.
    wait.mockReturnValue(new Promise(() => {}));
    void definirMemoire("stocks", "Une note");
    await expect(ouvrirProjet("ventes")).resolves.toBe("route");
  });

  it.each([
    ["du même projet", () => definirMemoire("ventes", "Une note"), () => ouvrirProjet("ventes")],
    ["sans projet", () => creerProjet("Stocks"), () => ouvrirProjet("ventes")],
    ["d'un projet, pour une lecture globale", () => definirMemoire("a", "x"), listerModeles],
  ])("attend jusqu'au bout une écriture %s", async (_cas, ecrire, lire) => {
    // Bug attrapé : un écran relit l'état d'avant, puis enregistre une liste où l'écriture en
    // attente manque : elle est effacée en silence.
    let finir: (sortie: unknown) => void = () => {};
    wait.mockReturnValue(new Promise((r) => (finir = r)));
    vi.useFakeTimers();
    const ecriture = ecrire();
    const lecture = lire();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(requete).not.toHaveBeenCalled();
    finir({ ok: true, erreur: null, resultat: "file" });
    await ecriture;
    await expect(lecture).resolves.toBe("route");
  });
});
