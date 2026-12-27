import { afterEach, describe, expect, it, vi } from "vitest";
import {
  controlerQualite,
  definirClient,
  lireDepots,
  proposerTests,
  type ControleQualite,
  type EntreeDepot,
  type TestContrat,
} from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

describe("qualité et dépôts (spec 27)", () => {
  it("proposerTests appelle proposer_tests et rend la liste", async () => {
    const test: TestContrat = { type: "non_nul", colonne: "date", severite: "bloquant" };
    const wait = clientSimule({ ok: true, erreur: null, resultat: [test] });

    await expect(proposerTests("p", "ventes")).resolves.toEqual([test]);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "proposer_tests", projet: "p", table: "ventes" },
    });
  });

  it("controlerQualite appelle controler_qualite et rend le contrôle", async () => {
    const controle: ControleQualite = {
      controle_le: "2026-12-06T10:00:00",
      empreinte: "abc",
      resultats: [{ id: 1, etat: "echec", constate: "14 combinaisons en double" }],
    };
    const wait = clientSimule({ ok: true, erreur: null, resultat: controle });

    await expect(controlerQualite("p", "ventes")).resolves.toEqual(controle);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "controler_qualite", projet: "p", table: "ventes" },
    });
  });

  it("lireDepots appelle lire_depots et lève le message d'une source inconnue", async () => {
    const depots: EntreeDepot[] = [
      { depose_le: "2026-12-06T10:00:00", empreinte: "abc", lignes: 3, derive: [] },
    ];
    const wait = clientSimule({ ok: true, erreur: null, resultat: depots });
    await expect(lireDepots("p", "ventes")).resolves.toEqual(depots);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lire_depots", projet: "p", table: "ventes" },
    });

    clientSimule({ ok: false, erreur: "Source inconnue : x.", resultat: null });
    await expect(lireDepots("p", "x")).rejects.toThrow("Source inconnue : x.");
  });
});
