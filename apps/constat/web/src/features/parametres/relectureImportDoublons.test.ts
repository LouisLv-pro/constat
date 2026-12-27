import { describe, expect, it } from "vitest";
import type { TestContrat } from "@/lib/projets";
import {
  appliquerSelectionImport,
  elementsImportARelire,
  empreinteTest,
  type ContratImportable,
  type PropositionImport,
} from "./relectureImport";

// Défaut connu de la spec 53 : réimporter le même fichier doublait les tests déjà au contrat.

const NON_NUL_CA: TestContrat = { type: "non_nul", severite: "bloquant", colonne: "ca" };

function contrat(tests: TestContrat[]): ContratImportable {
  return {
    titre: "Ventes",
    description: "d",
    grain: "g",
    cle: ["id"],
    origine_cle: "regle",
    tests,
    colonnes: [
      { nom: "id", libelle: "Id", description: "d", sensible: false },
      { nom: "ca", libelle: "CA", description: "d", sensible: false },
    ],
  };
}

function proposition(tests: TestContrat[]): PropositionImport {
  return { source: {}, colonnes: [], cle: [], tests, rejets: [] };
}

describe("réimport du même fichier", () => {
  it("ne coche pas un test déjà au contrat, même avec un id et une autre sévérité", () => {
    const actuel = contrat([{ ...NON_NUL_CA, id: 4, severite: "avertissement" }]);

    const elements = elementsImportARelire(actuel, proposition([NON_NUL_CA]));

    expect(elements).toHaveLength(1);
    expect(elements[0]?.coche).toBe(false);
  });

  it("n'ajoute pas un test identique même s'il est coché à la main", () => {
    const actuel = contrat([{ ...NON_NUL_CA, id: 4 }]);
    const elements = elementsImportARelire(actuel, proposition([NON_NUL_CA])).map((e) => ({
      ...e,
      coche: true,
    }));

    expect(appliquerSelectionImport(actuel, elements).tests).toHaveLength(1);
  });

  it("ajoute un test différent (autre colonne) et dédoublonne deux tests identiques du fichier", () => {
    const actuel = contrat([NON_NUL_CA]);
    const autre: TestContrat = { type: "non_nul", severite: "bloquant", colonne: "id" };
    const elements = elementsImportARelire(actuel, proposition([autre, autre]));

    const resultat = appliquerSelectionImport(actuel, elements);

    expect(resultat.tests).toHaveLength(2);
    expect(resultat.tests?.[1]).not.toHaveProperty("id");
  });

  it("distingue deux tests de même type aux arguments différents", () => {
    const a: TestContrat = { type: "plage", severite: "bloquant", colonne: "ca", min: 0 };
    const b: TestContrat = { type: "plage", severite: "bloquant", colonne: "ca", min: 1 };

    expect(empreinteTest(a)).not.toBe(empreinteTest(b));
    expect(empreinteTest({ ...a, colonne: undefined, colonnes: ["ca"] })).toBe(empreinteTest(a));
  });
});
