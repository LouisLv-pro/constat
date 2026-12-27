import { describe, expect, it, vi } from "vitest";
import { creerGardeBrouillons, DECLARATION_SOURCE } from "./gardeBrouillons";

const cible = { type: "rubrique", cible: "source:ventes" } as const;

function declaration(modifie: boolean) {
  return { modifie, enregistrer: vi.fn(() => Promise.resolve(true)), abandonner: vi.fn() };
}

describe("changer de source avec un calendrier modifié (spec 50)", () => {
  it("change de source sans demander quand seul le calendrier est modifié", () => {
    const garde = creerGardeBrouillons();
    garde.declarerBrouillon("donnees", declaration(true)); // fusion : le calendrier est modifié
    garde.declarerBrouillon(DECLARATION_SOURCE, declaration(false));
    const executer = vi.fn();

    expect(garde.demanderSortie(DECLARATION_SOURCE, cible, executer)).toBe(true);
    expect(executer).toHaveBeenCalledOnce();
    expect(garde.boiteOuverte()).toBeNull();
  });

  it("demande quand la fiche est modifiée, et « Abandonner » n'abandonne que la fiche", () => {
    const garde = creerGardeBrouillons();
    const fusion = declaration(true);
    const source = declaration(true);
    garde.declarerBrouillon("donnees", fusion);
    garde.declarerBrouillon(DECLARATION_SOURCE, source);
    const executer = vi.fn();

    expect(garde.demanderSortie(DECLARATION_SOURCE, cible, executer)).toBe(false);
    expect(executer).not.toHaveBeenCalled();
    garde.abandonner();

    expect(source.abandonner).toHaveBeenCalledOnce();
    expect(fusion.abandonner).not.toHaveBeenCalled();
    expect(executer).toHaveBeenCalledOnce();
  });
});
