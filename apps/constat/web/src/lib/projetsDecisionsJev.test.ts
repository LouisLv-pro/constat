import { afterEach, describe, expect, it, vi } from "vitest";
import { definirClient, lireDecisionsJev, type DecisionsJevProjet } from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

// Spec 92 : `a_enregistrer` remplace `memoire` (le cast tient jusqu'au changement du type).
const DECISIONS = {
  nature: {
    reponses: 4,
    part_accords: 0.75,
    ecarts: [{ cible: "message", reponse: "question", probabilite: 0.91 }],
  },
  a_enregistrer: {
    reponses: 2,
    part_accords: 1,
    ecarts: [],
  },
  skill: {
    reponses: 3,
    part_accords: 0.67,
    ecarts: [{ cible: "message", reponse: "bilan", probabilite: 0.84 }],
  },
  sensible: {
    reponses: 5,
    part_accords: 0.8,
    ecarts: [{ cible: "contact", reponse: true, probabilite: 0.91 }],
  },
  role: {
    reponses: 0,
    part_accords: 0,
    ecarts: [],
  },
  additivite: {
    reponses: 1,
    part_accords: 0,
    ecarts: [{ cible: "stock_fin", reponse: "stock", probabilite: 0.82 }],
  },
  // Spec 56 : la composition d'un graphique s'ajoute aux six décisions.
  composition: {
    reponses: 2,
    part_accords: 0.5,
    ecarts: [
      {
        cible: "sections[0].diapositives[1].graphiques[0]",
        reponse: "barres",
        probabilite: 0.7,
      },
    ],
  },
  gabarit: {
    reponses: 1,
    part_accords: 1,
    ecarts: [],
  },
} as unknown as DecisionsJevProjet;

describe("décisions Jev en mode ombre (spec 42)", () => {
  it("appelle lire_decisions_jev avec le projet et rend les six décisions", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: DECISIONS });

    await expect(lireDecisionsJev("ventes")).resolves.toEqual(DECISIONS);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lire_decisions_jev", projet: "ventes" },
    });
  });

  it("remonte le refus du serveur pour un projet inconnu", async () => {
    const message = "Projet inconnu : inexistant.";
    clientSimule({ ok: false, erreur: message, resultat: null });

    await expect(lireDecisionsJev("inexistant")).rejects.toThrow(message);
  });
});
