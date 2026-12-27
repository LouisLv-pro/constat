import { describe, expect, it } from "vitest";
import { libelleComposition } from "./compositions";

// Spec 77 : les quatre compositions nouvelles ont un libellé français dans le menu de
// composition. `libelleComposition` rend le nom brut d'une composition inconnue : un libellé
// oublié se voit à ce que le nom revient tel quel. La spec ne fixe pas le texte des libellés.

const NOUVELLES = ["pente", "carte_chaleur", "petits_multiples", "nuage"];
const DIX_NEUF = [
  "courbe",
  "barres",
  "barres_groupees",
  "barres_empilees",
  "chiffre_cle",
  "rangee_kpi",
  "contributions",
  "kpi_tendance",
  "barres_courbe",
  "cascade",
  "realise_objectif",
  "tableau",
  "anneau",
  "barres_classees",
  "aire",
  ...NOUVELLES,
];

describe("libellés des compositions de la spec 77", () => {
  // Bug attrapé : « carte_chaleur » affiché tel quel dans le menu, ou deux entrées du menu au
  // même libellé.
  it("nomme chaque composition nouvelle en français, d'un libellé propre", () => {
    for (const composition of NOUVELLES) {
      const libelle = libelleComposition(composition);
      expect(libelle, composition).not.toBe(composition);
      expect(libelle, composition).not.toMatch(/_/);
      expect(libelle, composition).toMatch(/^[A-ZÀ-Ý]/);
    }
    const libelles = DIX_NEUF.map((c) => libelleComposition(c));
    expect(new Set(libelles).size).toBe(DIX_NEUF.length);
  });
});
