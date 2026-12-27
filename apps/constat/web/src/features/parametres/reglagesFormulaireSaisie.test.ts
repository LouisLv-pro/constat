import { describe, expect, it, vi } from "vitest";
import type { Reglage } from "@/lib/projets";
import { champReglage, enregistrerReglages, erreursSaisie } from "./reglagesFormulaire";

// Spec 62, corrections de relecture : valeur hors liste et séparateurs de milliers à la saisie.

function reglage(surcharges: Partial<Reglage>): Reglage {
  return {
    nom: "X",
    libelle: "Libellé X",
    valeur: "",
    defaut: "",
    source: "defaut",
    type: "liste",
    min: null,
    max: null,
    choix: null,
    ...surcharges,
  };
}

describe("rubrique Général : valeur en usage hors liste (spec 62)", () => {
  // Bug attrapé : `CONSTAT_MODEL` posé hors des modèles permis, la liste s'affiche vide.
  it("ajoute en tête une option pour la valeur courante absente des choix", () => {
    const modele = reglage({
      nom: "MODEL",
      valeur: "anthropic:inconnu",
      source: "environnement",
      choix: ["a:b", "c:d"],
    });

    const options = champReglage(modele).options;

    expect(options[0]).toEqual({
      valeur: "anthropic:inconnu",
      libelle: "anthropic:inconnu (hors liste)",
    });
    expect(options.map((o) => o.valeur)).toEqual(["anthropic:inconnu", "a:b", "c:d"]);
  });

  it("n'ajoute rien quand la valeur courante est dans les choix", () => {
    const modele = reglage({ nom: "MODEL", valeur: "a:b", choix: ["a:b", "c:d"] });

    expect(champReglage(modele).options.map((o) => o.valeur)).toEqual(["a:b", "c:d"]);
  });
});

describe("rubrique Général : séparateurs de milliers à la saisie (spec 62)", () => {
  const tokens = reglage({
    nom: "BUDGET_TOKENS_PAR_FIL",
    type: "entier",
    valeur: 300_000,
    min: 10_000,
    max: 10_000_000,
  });

  // Bug attrapé : « 300 000 », tel qu'affiché, est refusé comme non numérique.
  it("accepte espaces, insécables et fines insécables, et envoie le nombre", async () => {
    for (const brut of ["500 000", "500 000", "500 000", "500000"]) {
      expect(erreursSaisie([tokens], { BUDGET_TOKENS_PAR_FIL: brut }), brut).toEqual({});
      const definir = vi.fn(async (_valeurs: Record<string, string | number>) => ({}));
      await enregistrerReglages([tokens], { BUDGET_TOKENS_PAR_FIL: brut }, definir);
      expect(definir.mock.calls[0]?.[0]).toEqual({ BUDGET_TOKENS_PAR_FIL: 500_000 });
    }
  });

  it("garde la virgule décimale avec des espaces et refuse un nombre hors bornes", () => {
    const cout = reglage({ nom: "C", type: "nombre", valeur: 2, min: 0.1, max: 1000 });

    expect(erreursSaisie([cout], { C: "1 000,5" }).C).toBeTruthy();
    expect(erreursSaisie([cout], { C: "999,5" })).toEqual({});
    expect(
      erreursSaisie([tokens], { BUDGET_TOKENS_PAR_FIL: "9 999" }).BUDGET_TOKENS_PAR_FIL,
    ).toBeTruthy();
  });
});
