import { afterEach, describe, expect, it, vi, type Mock } from "vitest";
import { chercherFils, definirClient, lireFil } from "@/lib/conversations";

function client(get?: Mock) {
  const threads = {
    create: vi.fn(),
    search: vi.fn(),
    update: vi.fn(),
    getState: vi.fn(),
    delete: vi.fn(),
  };
  definirClient({ threads: get ? { ...threads, get } : threads });
}

describe("lecture d'un fil par son id (spec 54)", () => {
  afterEach(() => definirClient(undefined));

  it("rend le titre et le fil d'origine d'un fil absent de la première page", async () => {
    const get = vi.fn().mockResolvedValue({
      thread_id: "ancien",
      updated_at: "2026-12-01T10:00:00Z",
      metadata: { titre: "Bilan T3", suite_de: "plus-ancien" },
    });
    client(get);
    const fil = await lireFil("ancien");
    expect(get).toHaveBeenCalledWith("ancien");
    expect(fil).toMatchObject({ id: "ancien", titre: "Bilan T3", suiteDe: "plus-ancien" });
  });

  it("rend null quand le fil est introuvable ou que le client ne sait pas le lire", async () => {
    client(vi.fn().mockRejectedValue(new Error("404")));
    expect(await lireFil("inconnu")).toBeNull();
    client();
    expect(await lireFil("x")).toBeNull();
  });
});

describe("recherche de fils par leur id", () => {
  afterEach(() => definirClient(undefined));

  // Bug attrapé : un fil d'origine supprimé est lu par son id, le serveur répond 404 et la console
  // garde une erreur à chaque ouverture de la suite.
  it("rend les fils présents, sans lire un fil absent par son id", async () => {
    const get = vi.fn();
    const search = vi.fn().mockResolvedValue([
      {
        thread_id: "present",
        updated_at: "2026-12-01T10:00:00Z",
        metadata: { titre: "Bilan T3" },
      },
    ]);
    definirClient({
      threads: {
        create: vi.fn(),
        search,
        update: vi.fn(),
        getState: vi.fn(),
        delete: vi.fn(),
        get,
      },
    });

    const fils = await chercherFils(["present", "supprime"]);

    expect(fils.map((f) => [f.id, f.titre])).toEqual([["present", "Bilan T3"]]);
    expect(search).toHaveBeenCalledWith(
      expect.objectContaining({ ids: ["present", "supprime"], limit: 2 }),
    );
    expect(get).not.toHaveBeenCalled();
  });
});
