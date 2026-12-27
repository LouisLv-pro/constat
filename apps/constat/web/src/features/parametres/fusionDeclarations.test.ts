import { describe, expect, it, vi } from "vitest";
import { fusionnerDeclarations } from "./gardeBrouillons";

function declaration(modifie: boolean, ok = true) {
  return {
    modifie,
    enregistrer: vi.fn(() => Promise.resolve(ok)),
    abandonner: vi.fn(),
  };
}

describe("fusionnerDeclarations", () => {
  it("est modifiée quand une seule des deux l'est", () => {
    expect(fusionnerDeclarations(declaration(false), declaration(true)).modifie).toBe(true);
    expect(fusionnerDeclarations(declaration(false), declaration(false)).modifie).toBe(false);
  });

  it("n'enregistre que la déclaration modifiée", async () => {
    const a = declaration(false);
    const b = declaration(true);
    expect(await fusionnerDeclarations(a, b).enregistrer()).toBe(true);
    expect(a.enregistrer).not.toHaveBeenCalled();
    expect(b.enregistrer).toHaveBeenCalledOnce();
  });

  it("échoue si un des deux enregistrements échoue, sans interrompre l'autre", async () => {
    const a = declaration(true, false);
    const b = declaration(true);
    expect(await fusionnerDeclarations(a, b).enregistrer()).toBe(false);
    expect(b.enregistrer).toHaveBeenCalledOnce();
  });

  it("n'abandonne que ce qui est modifié", () => {
    const a = declaration(true);
    const b = declaration(false);
    fusionnerDeclarations(a, b).abandonner?.();
    expect(a.abandonner).toHaveBeenCalledOnce();
    expect(b.abandonner).not.toHaveBeenCalled();
  });
});
