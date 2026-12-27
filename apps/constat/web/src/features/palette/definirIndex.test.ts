import { describe, expect, it, vi } from "vitest";
import { creerControleurPalette, type EntreePalette } from "./palette";

function entree(id: string, lancer = vi.fn()): EntreePalette {
  return { id, libelle: id, groupe: "g", categorie: "commande", motsCles: [], lancer };
}

describe("définirIndex du contrôleur de palette", () => {
  it("lance la ligne survolée, pas celle d'avant, à Entrée", () => {
    const a = vi.fn();
    const b = vi.fn();
    const c = vi.fn();
    const c1 = creerControleurPalette();
    c1.ouvrir(null);
    c1.definirIndex(2, 3);
    expect(c1.etat().indexActif).toBe(2);
    c1.valider([entree("a", a), entree("b", b), entree("c", c)]);
    expect(c).toHaveBeenCalledOnce();
    expect(a).not.toHaveBeenCalled();
    expect(b).not.toHaveBeenCalled();
  });

  it("borne l'index et rend 0 sans résultat", () => {
    const c = creerControleurPalette();
    c.ouvrir(null);
    c.definirIndex(9, 3);
    expect(c.etat().indexActif).toBe(2);
    c.definirIndex(-4, 3);
    expect(c.etat().indexActif).toBe(0);
    c.definirIndex(5, 0);
    expect(c.etat().indexActif).toBe(0);
  });
});
