import { afterEach, describe, expect, it, vi, type Mock } from "vitest";
import {
  creerConversation,
  definirClient,
  listerConversations,
  supprimerConversation,
  type ClientFils,
} from "@/lib/conversations";

function clientSimule(surcharge: Partial<Record<keyof ClientFils["threads"], Mock>> = {}) {
  const threads = {
    create: vi.fn().mockResolvedValue({ thread_id: "fil-1", updated_at: "" }),
    search: vi.fn().mockResolvedValue([]),
    update: vi.fn().mockResolvedValue(undefined),
    getState: vi.fn().mockResolvedValue({ values: { messages: [] } }),
    delete: vi.fn().mockResolvedValue(undefined),
    ...surcharge,
  };
  definirClient({ threads });
  return threads;
}

afterEach(() => definirClient(undefined));

describe("lib/conversations", () => {
  it("crée un fil avec le projet et un titre sur une ligne de 60 caractères au plus", async () => {
    const threads = clientSimule();
    const message = "Compare  les ventes\npar agence " + "très longue ".repeat(10);

    await expect(creerConversation("ventes", message)).resolves.toBe("fil-1");

    const metadata = threads.create.mock.lastCall?.[0].metadata;
    expect(metadata.projet).toBe("ventes");
    expect(metadata.titre).toMatch(/^Compare les ventes par agence/);
    expect(metadata.titre).not.toMatch(/\n/);
    expect(metadata.titre.length).toBeLessThanOrEqual(60);
  });

  it("garde tel quel un titre court", async () => {
    const threads = clientSimule();
    await creerConversation("ventes", "  Bonjour  ");
    expect(threads.create.mock.lastCall?.[0].metadata.titre).toBe("Bonjour");
  });

  it("liste les fils du projet, du plus récent au plus ancien, 30 au plus", async () => {
    const fils = Array.from({ length: 35 }, (_, i) => ({
      thread_id: `fil-${i}`,
      updated_at: new Date(Date.UTC(2026, 10, 1 + i)).toISOString(),
      metadata: { projet: "ventes", titre: `Question ${i}` },
    }));
    const threads = clientSimule({ search: vi.fn().mockResolvedValue(fils) });

    const { conversations: liste, aPlus } = await listerConversations("ventes");

    const requete = threads.search.mock.lastCall?.[0];
    expect(requete.metadata).toEqual({ projet: "ventes" });
    // Spec 46 : un fil de plus que la page est demandé pour savoir s'il en reste.
    expect(requete.limit).toBe(31);
    expect(requete.sortBy).toBe("updated_at");
    expect(requete.sortOrder).toBe("desc");
    expect(aPlus).toBe(true);
    expect(liste).toHaveLength(30);
    expect(liste[0]).toMatchObject({ id: "fil-34", titre: "Question 34" });
    expect(liste[1]?.id).toBe("fil-33");
  });

  it("donne un titre par défaut à un fil sans titre", async () => {
    clientSimule({
      search: vi.fn().mockResolvedValue([{ thread_id: "a", updated_at: "2026-11-01T00:00:00Z" }]),
    });
    expect((await listerConversations("ventes")).conversations[0]?.titre).toBe("Sans titre");
  });

  it("supprime le fil demandé", async () => {
    const threads = clientSimule();
    await supprimerConversation("fil-9");
    expect(threads.delete).toHaveBeenCalledWith("fil-9");
  });

  it("arrête les tours en cours ou en attente du fil avant de le supprimer", async () => {
    // Bug réel : le fil disparaissait, son tour occupait la file de l'agent jusqu'à sa fin.
    const ordre: string[] = [];
    const threads = clientSimule({
      delete: vi.fn(async () => void ordre.push("supprimer")),
    });
    const list = vi.fn().mockResolvedValue([
      { run_id: "fini", status: "success" },
      { run_id: "tourne", status: "running" },
      { run_id: "attend", status: "pending" },
    ]);
    const cancel = vi.fn(async (_fil: string, run: string) => void ordre.push(run));
    definirClient({ threads, runs: { list, cancel } });

    await supprimerConversation("fil-9");

    expect(ordre).toEqual(["tourne", "attend", "supprimer"]);
  });

  it("supprime le fil même si l'arrêt de ses tours échoue", async () => {
    const threads = clientSimule();
    const list = vi.fn().mockResolvedValue([{ run_id: "tourne", status: "running" }]);
    const cancel = vi.fn().mockRejectedValue(new Error("409"));
    definirClient({ threads, runs: { list, cancel } });

    await supprimerConversation("fil-9");

    expect(cancel).toHaveBeenCalled();
    expect(threads.delete).toHaveBeenCalledWith("fil-9");
  });

  it("convertit une erreur du serveur en erreur au message lisible", async () => {
    clientSimule({
      search: vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
      create: vi.fn().mockRejectedValue(new Error("500")),
      delete: vi.fn().mockRejectedValue(new Error("404")),
    });

    await expect(listerConversations("ventes")).rejects.toThrow(/serveur de l'agent ne répond pas/);
    await expect(creerConversation("ventes", "salut")).rejects.toThrow(/Création/);
    await expect(supprimerConversation("x")).rejects.toThrow(/Suppression/);
    await expect(listerConversations("ventes")).rejects.not.toThrow(/Failed to fetch/);
  });
});
