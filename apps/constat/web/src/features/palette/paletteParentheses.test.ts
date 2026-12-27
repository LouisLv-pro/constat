import { describe, expect, it } from "vitest";
import { rechercherPalette, type EntreePalette } from "./palette";

// Spec 43 : un mot qui commence par la saisie passe avant une correspondance dans une parenthèse.

function entree(id: string, libelle: string, motsCles: string[] = []): EntreePalette {
  return {
    id,
    libelle,
    groupe: "Commandes",
    categorie: "commande",
    motsCles,
    lancer: () => undefined,
  } as EntreePalette;
}

describe("classement de la palette et parenthèses", () => {
  it("classe « Ouvrir les paramètres » avant « Contexte (Paramètres) » pour « param »", () => {
    const entrees = [
      entree("contexte", "Contexte (Paramètres)"),
      entree("ouvrir", "Ouvrir les paramètres"),
    ];
    const ids = rechercherPalette(entrees, "param", []).map((e) => e.id);
    expect(ids).toEqual(["ouvrir", "contexte"]);
  });

  it("trouve encore un libellé dont seule la parenthèse correspond", () => {
    const ids = rechercherPalette([entree("contexte", "Contexte (Paramètres)")], "param", []).map(
      (e) => e.id,
    );
    expect(ids).toEqual(["contexte"]);
  });
});
