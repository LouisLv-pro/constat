import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  apercuEdition,
  catalogueFournisseur,
  creerProjet,
  definirClient,
  lireAnalyse,
  lireReglages,
  lireSupport,
  listerModeles,
  ouvrirProjet,
} from "@/lib/projets";

// Spec 96 : sans client injecté, les lectures vont à la route, le reste à la file des runs.

const { wait } = vi.hoisted(() => ({ wait: vi.fn() }));
vi.mock("@langchain/langgraph-sdk", () => ({
  Client: class {
    runs = { wait };
  },
}));

const DE_LA_FILE = { ok: true, erreur: null, resultat: "file" };
const requete = vi.fn();

function reponse(status: number, corps: unknown): Response {
  return new Response(JSON.stringify(corps), { status });
}

beforeEach(() => {
  definirClient(undefined);
  wait.mockReset().mockResolvedValue(DE_LA_FILE);
  requete.mockReset();
  vi.stubGlobal("fetch", requete);
});

afterEach(() => {
  definirClient(undefined);
  vi.unstubAllGlobals();
});

describe("lectures hors de la file (spec 96)", () => {
  it("lit un projet par la route, sans lancer de run", async () => {
    requete.mockResolvedValue(reponse(200, { ok: true, erreur: null, resultat: { id: "ventes" } }));
    await expect(ouvrirProjet("ventes")).resolves.toEqual({ id: "ventes" });
    const [adresse, init] = requete.mock.calls[0] as [string, RequestInit];
    expect(adresse).toMatch(/\/constat\/projet\/lecture$/);
    expect(JSON.parse(init.body as string)).toEqual({ action: "ouvrir", projet: "ventes" });
    expect(wait).not.toHaveBeenCalled();
  });

  it("ouvre un support par la route, et laisse son aperçu d'édition dans la file (spec 98)", async () => {
    // Bug attrapé : ouvrir un support attend la fin du tour, ou un aperçu se lit pendant que
    // l'agent réécrit l'analyse qu'il masque.
    const lu = { support: { diapositives: [] }, logo: null };
    requete.mockResolvedValue(reponse(200, { ok: true, erreur: null, resultat: lu }));
    await expect(lireSupport("ventes", "bilan", 1)).resolves.toEqual(lu);
    expect(wait).not.toHaveBeenCalled();

    await apercuEdition("ventes", "bilan", 1, []);
    await lireAnalyse("ventes", "ca-par-ville");
    expect(requete).toHaveBeenCalledTimes(1);
    expect(wait).toHaveBeenCalledTimes(2);
  });

  it("garde le message d'un refus de l'agent, sans redemander par la file", async () => {
    requete.mockResolvedValue(
      reponse(200, { ok: false, erreur: "Projet inconnu : ventes.", resultat: null }),
    );
    await expect(ouvrirProjet("ventes")).rejects.toThrow("Projet inconnu : ventes.");
    expect(wait).not.toHaveBeenCalled();
  });

  it("ne fait qu'une demande pour deux lectures identiques au même instant (spec 98)", async () => {
    // Bug attrapé : chaque support se calcule deux fois, l'un ralentissant l'autre.
    requete.mockImplementation(() =>
      Promise.resolve(reponse(200, { ok: true, erreur: null, resultat: { id: "ventes" } })),
    );
    await Promise.all([ouvrirProjet("ventes"), ouvrirProjet("ventes"), ouvrirProjet("stocks")]);
    expect(requete).toHaveBeenCalledTimes(2);
  });

  it("relit vraiment une lecture redemandée plus tard, même si la première court encore", async () => {
    // Bug attrapé : la relecture de fin de tour reçoit l'état lu avant l'écriture de l'agent.
    const reponses: ((r: Response) => void)[] = [];
    requete.mockImplementation(() => new Promise((r) => reponses.push(r)));
    const avant = ouvrirProjet("ventes");
    await new Promise((r) => setTimeout(r, 0));
    const apres = ouvrirProjet("ventes");
    await new Promise((r) => setTimeout(r, 0));
    expect(reponses).toHaveLength(2);
    reponses[1]?.(reponse(200, { ok: true, erreur: null, resultat: "nouveau" }));
    reponses[0]?.(reponse(200, { ok: true, erreur: null, resultat: "ancien" }));
    await expect(avant).resolves.toBe("ancien");
    await expect(apres).resolves.toBe("nouveau");
  });

  it("laisse les écritures dans la file", async () => {
    // Bug attrapé : deux écritures courent en même temps sur les mêmes fichiers.
    await creerProjet("Ventes");
    await catalogueFournisseur("openrouter", true);
    expect(requete).not.toHaveBeenCalled();
    expect(wait).toHaveBeenCalledTimes(2);
  });

  it("attend les écritures déjà lancées avant de lire", async () => {
    // Bug attrapé : un onglet ouvert juste après un enregistrement montre l'ancien état.
    let finir: (sortie: unknown) => void = () => {};
    wait.mockReturnValue(new Promise((r) => (finir = r)));
    requete.mockImplementation(() =>
      Promise.resolve(reponse(200, { ok: true, erreur: null, resultat: "route" })),
    );
    const ecriture = creerProjet("Ventes");
    const lecture = lireReglages();
    await new Promise((r) => setTimeout(r, 0));
    expect(requete).not.toHaveBeenCalled();
    finir(DE_LA_FILE);
    await ecriture;
    await expect(lecture).resolves.toBe("route");
  });

  it("lit quand même après une écriture en échec", async () => {
    wait.mockRejectedValue(new Error("coupé"));
    requete.mockResolvedValue(reponse(200, { ok: true, erreur: null, resultat: "route" }));
    const ecriture = creerProjet("Ventes");
    const lecture = lireReglages();
    await expect(ecriture).rejects.toThrow();
    await expect(lecture).resolves.toBe("route");
  });

  it.each([
    ["absente (agent pas encore redémarré)", () => Promise.resolve(reponse(404, "Not Found"))],
    ["qui renvoie à la file", () => Promise.resolve(reponse(409, { erreur: "file" }))],
    ["qui rend autre chose", () => Promise.resolve(reponse(200, "bonjour"))],
    ["injoignable", () => Promise.reject(new TypeError("Failed to fetch"))],
  ])("repasse par la file quand la route est %s", async (_cas, repondre) => {
    // Bug attrapé : un onglet reste vide alors que la file saurait répondre.
    requete.mockImplementation(repondre);
    await expect(lireReglages()).resolves.toBe("file");
    await expect(listerModeles()).resolves.toBe("file");
    expect(wait).toHaveBeenCalledTimes(2);
  });
});
