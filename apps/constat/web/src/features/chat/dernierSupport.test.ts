import { describe, expect, it } from "vitest";
import type { Artefact } from "./types";
import { dernierSupport } from "./dernierSupport";

// Spec 07, R10 : rouvrir une conversation rouvre son dernier support. `dernierSupport` lit
// l'état d'un fil (tel que `useStream` le rend à la reprise) et donne la fiche à afficher.

function fiche(support: string, version: number): Artefact {
  return { support, version, titre: `Bilan ${support}`, diapositives: 3, avertissements: [] };
}

describe("dernierSupport", () => {
  it("rend le dernier support produit dans le fil", () => {
    const etat = { artefacts: [fiche("ventes", 1), fiche("couts", 1), fiche("marges", 2)] };

    expect(dernierSupport(etat)).toEqual(fiche("marges", 2));
  });

  it("rend la dernière version quand le même support a été recomposé", () => {
    const etat = { artefacts: [fiche("ventes", 1), fiche("ventes", 2)] };

    expect(dernierSupport(etat)).toEqual(fiche("ventes", 2));
  });

  it("rend le seul support d'un fil qui n'en a produit qu'un", () => {
    expect(dernierSupport({ artefacts: [fiche("ventes", 1)] })).toEqual(fiche("ventes", 1));
  });

  it("ne rend rien pour un fil sans support", () => {
    expect(dernierSupport({ artefacts: [] })).toBeNull();
  });

  it("ne rend rien pour un fil ancien sans clé artefacts", () => {
    expect(dernierSupport({})).toBeNull();
  });

  it("ne rend rien tant que l'état du fil n'est pas chargé", () => {
    expect(dernierSupport(undefined)).toBeNull();
    expect(dernierSupport(null)).toBeNull();
  });
});
