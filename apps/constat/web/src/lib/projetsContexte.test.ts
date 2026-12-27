import { afterEach, describe, expect, it, vi } from "vitest";
import { definirClient, lireContexte, type ContexteProjetLu } from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

const CONTEXTE_EXEMPLE: ContexteProjetLu = {
  contexte: "<contexte_projet>\nSources :\n- ventes\n</contexte_projet>",
  sections: {
    sources: {
      caracteres: 4200,
      etat: "reduite",
      niveau: "sans_exemples",
      budget: 12000,
    },
    glossaire: {
      caracteres: 0,
      etat: "vide",
      budget: 8000,
    },
  },
};

describe("lireContexte (spec 41)", () => {
  it("appelle l'action lire_contexte et rend la tête et le dictionnaire des sections", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: CONTEXTE_EXEMPLE });

    await expect(lireContexte("ventes")).resolves.toEqual(CONTEXTE_EXEMPLE);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lire_contexte", projet: "ventes" },
    });
  });

  it("propage un refus du serveur en ErreurProjet", async () => {
    clientSimule({ ok: false, erreur: "Projet inconnu.", resultat: null });

    await expect(lireContexte("inconnu")).rejects.toThrow("Projet inconnu.");
  });
});
