import { describe, expect, it, vi } from "vitest";
import { enregistrerOuvertureDepot, ouvrirSelecteurDepot } from "./pontDepot";

describe("pont du dépôt", () => {
  it("rend faux tant qu'aucun champ fichier n'est monté", () => {
    expect(ouvrirSelecteurDepot()).toBe(false);
  });

  it("appelle la fonction d'ouverture enregistrée, puis plus rien une fois retirée", () => {
    const ouvrir = vi.fn();
    const retirer = enregistrerOuvertureDepot(ouvrir);
    expect(ouvrirSelecteurDepot()).toBe(true);
    expect(ouvrir).toHaveBeenCalledOnce();
    retirer();
    expect(ouvrirSelecteurDepot()).toBe(false);
  });

  it("un retrait tardif d'une ancienne fonction ne retire pas la nouvelle", () => {
    const a = vi.fn();
    const b = vi.fn();
    const retirerA = enregistrerOuvertureDepot(a);
    const retirerB = enregistrerOuvertureDepot(b);
    retirerA();
    expect(ouvrirSelecteurDepot()).toBe(true);
    expect(b).toHaveBeenCalledOnce();
    retirerB();
  });
});
