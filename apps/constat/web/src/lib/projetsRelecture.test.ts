import { afterEach, describe, expect, it, vi } from "vitest";
import { definirClient, lancerAssistant } from "@/lib/projets";

afterEach(() => definirClient(undefined));

describe("relecture d'un support (spec 52)", () => {
  it("appelle le graphe assistant avec l'entrée « relire » et rend les remarques", async () => {
    const sortie = {
      etat: "propose",
      proposition: {
        remarques: [
          { chemin: "conclusion[0]", nature: "redite", texte: "Redite de la section 1." },
        ],
      },
      rejets: ["Remarque sur sections[9] écartée : chemin inconnu."],
    };
    const wait = vi.fn().mockResolvedValue(sortie);
    definirClient({ runs: { wait } });

    const resultat = await lancerAssistant("relire", "ventes", { support: "bilan", version: 2 });

    expect(wait).toHaveBeenCalledWith(null, "assistant", {
      input: { assistant: "relire", projet: "ventes", cible: { support: "bilan", version: 2 } },
    });
    expect(resultat).toEqual(sortie);
  });

  it("rend un refus avec sa raison, sans proposition", async () => {
    definirClient({
      runs: {
        wait: vi.fn().mockResolvedValue({
          etat: "refuse",
          proposition: null,
          rejets: ["Projet sensible : modèle local requis."],
        }),
      },
    });

    const resultat = await lancerAssistant("relire", "ventes", { support: "bilan", version: 1 });

    expect(resultat.etat).toBe("refuse");
    expect(resultat.proposition).toBeNull();
    expect(resultat.rejets[0]).toContain("sensible");
  });
});
