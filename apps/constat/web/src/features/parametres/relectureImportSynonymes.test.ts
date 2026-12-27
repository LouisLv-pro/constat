import { describe, expect, it } from "vitest";
import type { TermeGlossaire } from "@/lib/projets";
import {
  appliquerSelectionImport,
  appliquerSynonymesImport,
  elementsImportARelire,
  estElementSynonymes,
  raisonImportBloque,
  toucheAuContrat,
  type ContratImportable,
  type PropositionImport,
} from "./relectureImport";

function contrat(): ContratImportable {
  return {
    titre: "Ventes",
    description: "",
    grain: "",
    colonnes: [{ nom: "ca", libelle: "Chiffre d'affaires", description: "", sensible: false }],
  };
}

function proposition(synonymes: string[]): PropositionImport {
  return {
    source: {},
    colonnes: [{ nom: "ca", synonymes }],
    cle: [],
    tests: [],
    rejets: [],
  };
}

const terme = (t: Partial<TermeGlossaire>): TermeGlossaire => ({
  terme: "CA",
  definition: "",
  synonymes: [],
  formule: "",
  colonnes: [],
  ...t,
});

describe("synonymes d'un import (spec 53)", () => {
  it("propose les synonymes de la colonne comme un élément du glossaire, coché", () => {
    const elements = elementsImportARelire(contrat(), proposition(["revenu", "ventes"]), {
      table: "ventes",
      termes: [],
    });
    const element = elements.find((e) => e.chemin === "colonnes.ca.synonymes");
    expect(element?.propose).toEqual(["revenu", "ventes"]);
    expect(element?.coche).toBe(true);
    expect(element && estElementSynonymes(element)).toBe(true);
  });

  it("ne propose pas un synonyme déjà au glossaire pour cette colonne, à la casse près", () => {
    const termes = [terme({ synonymes: ["Revenu"], colonnes: ["ventes.ca"] })];
    const elements = elementsImportARelire(contrat(), proposition(["revenu", "ventes"]), {
      table: "ventes",
      termes,
    });
    expect(elements.find((e) => e.chemin === "colonnes.ca.synonymes")?.propose).toEqual(["ventes"]);
    const aucun = elementsImportARelire(contrat(), proposition(["REVENU"]), {
      table: "ventes",
      termes,
    });
    expect(aucun.some(estElementSynonymes)).toBe(false);
  });

  it("ajoute les synonymes cochés au terme lié, sans toucher à la liste reçue", () => {
    const termes = [terme({ synonymes: ["revenu"], colonnes: ["ventes.ca"] })];
    const glossaire = { table: "ventes", termes };
    const elements = elementsImportARelire(contrat(), proposition(["ventes"]), glossaire);
    const suivants = appliquerSynonymesImport(glossaire, elements);
    expect(suivants?.[0]?.synonymes).toEqual(["revenu", "ventes"]);
    expect(termes[0]?.synonymes).toEqual(["revenu"]);
  });

  it("crée un terme nommé d'après le libellé, lié à la colonne, quand aucun n'existe", () => {
    const glossaire = { table: "ventes", termes: [] };
    const elements = elementsImportARelire(contrat(), proposition(["revenu"]), glossaire);
    const suivants = appliquerSynonymesImport(glossaire, elements, { ca: "Chiffre d'affaires" });
    expect(suivants).toEqual([
      {
        terme: "Chiffre d'affaires",
        definition: "",
        synonymes: ["revenu"],
        formule: "",
        colonnes: ["ventes.ca"],
      },
    ]);
  });

  it("n'écrit rien au glossaire quand la case est décochée", () => {
    const glossaire = { table: "ventes", termes: [] };
    const elements = elementsImportARelire(contrat(), proposition(["revenu"]), glossaire).map(
      (e) => ({ ...e, coche: false }),
    );
    expect(appliquerSynonymesImport(glossaire, elements)).toBeNull();
  });

  it("n'écrit pas les synonymes dans le contrat, et sait si le contrat est touché", () => {
    const base = contrat();
    const elements = elementsImportARelire(base, proposition(["revenu"]), {
      table: "ventes",
      termes: [],
    });
    expect(toucheAuContrat(elements)).toBe(false);
    expect(appliquerSelectionImport(base, elements)).toEqual(base);
  });
});

describe("import bloqué par une fiche modifiée (spec 53)", () => {
  it("donne une phrase tant que la fiche a des modifications, aucune sinon", () => {
    expect(raisonImportBloque(true)).toMatch(/non enregistrées/);
    expect(raisonImportBloque(false)).toBeNull();
  });
});
