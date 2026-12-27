import { afterEach, describe, expect, it, vi } from "vitest";
import { confirmerContrat, definirClient } from "@/lib/projets";

afterEach(() => definirClient(undefined));

describe("confirmerContrat", () => {
  it("appelle l'action sans liste de colonnes pour tout confirmer et rend contrat et complétude", async () => {
    const resultat = { contrat: { table: "t" }, completude: 0.5 };
    const wait = vi.fn().mockResolvedValue({ ok: true, erreur: null, resultat });
    definirClient({ runs: { wait } });

    await expect(confirmerContrat("ventes", "t")).resolves.toEqual(resultat);

    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "confirmer_contrat", projet: "ventes", table: "t" },
    });
  });

  it("transmet les colonnes nommées", async () => {
    const resultat = { contrat: { table: "t" }, completude: 0.5 };
    const wait = vi.fn().mockResolvedValue({ ok: true, erreur: null, resultat });
    definirClient({ runs: { wait } });

    await confirmerContrat("ventes", "t", ["ca"]);

    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "confirmer_contrat", projet: "ventes", table: "t", colonnes: ["ca"] },
    });
  });
});
