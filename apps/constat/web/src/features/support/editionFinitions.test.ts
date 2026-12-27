import { describe, expect, it } from "vitest";

// Spec 47, « Édition des textes : finitions » (amende spec 15) : libellé lisible tiré du chemin,
// compteur de caractères face à la limite, confirmation avant de quitter avec une saisie non
// publiée.
//
// Forme fixée par ces tests, ajoutée au module pur existant `features/support/edition.ts` :
// - `libelleChamp(chemin)` : libellé lisible tiré du chemin technique :
//   - `"titre"` -> `"Titre du support"` ; `"sous_titre"` -> `"Sous-titre du support"` ;
//   - `"sections[s].titre"` -> `"Section <s+1> : titre"` ;
//   - `"sections[0].diapositives[d].<champ>"` -> `"Diapositive <d+1> : <champ lisible>"`
//     (ex. `"sections[0].diapositives[1].titre"` -> `"Diapositive 2 : titre"`) ;
//   - `"sections[s].diapositives[d].<champ>"` (s > 0) ->
//     `"Section <s+1>, diapositive <d+1> : <champ lisible>"` ;
//   - `"conclusion[k]"` -> `"Conclusion, action <k+1>"` ;
//   - chemin inconnu -> rendu tel quel ;
// - le compteur suit la limite rendue par `lire_textes` (spec 55) : voir `compteur.test.ts` ;
// - `doitConfirmerSortieEdition(originaux, saisies)` : vrai s'il reste au moins une saisie non
//   publiée différente de l'original, faux sinon.
// Chargé à l'exécution : tant que ces exports manquent dans `edition.ts`, chaque test échoue.

interface TexteEditable {
  chemin: string;
  texte: string;
}

interface ModuleEditionFinitions {
  libelleChamp: (chemin: string) => string;
  doitConfirmerSortieEdition: (originaux: TexteEditable[], saisies: TexteEditable[]) => boolean;
}

const CHEMIN = "./edition";

async function charger(): Promise<ModuleEditionFinitions> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleEditionFinitions;
}

describe("libelleChamp", () => {
  // Bug attrapé : le chemin technique brut (`sections[0].diapositives[1].titre`) s'affiche au
  // lieu du libellé lisible demandé par la spec.
  it.each([
    ["sections[0].diapositives[1].titre", "Diapositive 2 : titre"],
    ["conclusion[0]", "Conclusion, action 1"],
    ["conclusion[2]", "Conclusion, action 3"],
    ["titre", "Titre du support"],
    ["sous_titre", "Sous-titre du support"],
    ["sections[0].titre", "Section 1 : titre"],
    ["sections[1].titre", "Section 2 : titre"],
    ["sections[0].diapositives[0].titre", "Diapositive 1 : titre"],
    ["sections[0].diapositives[0].sous_titre", "Diapositive 1 : sous-titre"],
    ["sections[0].diapositives[0].commentaire", "Diapositive 1 : commentaire"],
    ["sections[0].diapositives[0].mesure", "Diapositive 1 : mesure"],
    ["sections[1].diapositives[0].titre", "Section 2, diapositive 1 : titre"],
  ])("transforme %s en « %s »", async (chemin, attendu) => {
    const { libelleChamp } = await charger();

    expect(libelleChamp(chemin)).toBe(attendu);
  });

  // Cas « ne sait pas » : un chemin inattendu reste affiché tel quel sans lever.
  it("rend un chemin inconnu tel quel", async () => {
    const { libelleChamp } = await charger();

    expect(libelleChamp("champ_inconnu")).toBe("champ_inconnu");
  });
});

describe("doitConfirmerSortieEdition", () => {
  const originaux: TexteEditable[] = [
    { chemin: "titre", texte: "Bilan des ventes" },
    { chemin: "sections[0].diapositives[1].titre", texte: "Lyon gagne 12 %" },
    { chemin: "sections[0].diapositives[1].commentaire", texte: "Commentaire initial." },
  ];

  // Bug attrapé : quitter avec une modification en cours ferme le panneau sans prévenir et perd
  // la saisie.
  it("demande confirmation dès qu'un texte diffère de l'original", async () => {
    const { doitConfirmerSortieEdition } = await charger();
    const modifies = originaux.map((t) =>
      t.chemin === "sections[0].diapositives[1].titre"
        ? { ...t, texte: "Lyon gagne 9 %" }
        : { ...t },
    );

    expect(doitConfirmerSortieEdition(originaux, modifies)).toBe(true);
  });

  // Bug attrapé : vider un champ facultatif n'est pas vu comme une modification non publiée.
  it("demande confirmation quand un commentaire est vidé", async () => {
    const { doitConfirmerSortieEdition } = await charger();
    const vide = originaux.map((t) =>
      t.chemin === "sections[0].diapositives[1].commentaire" ? { ...t, texte: "" } : { ...t },
    );

    expect(doitConfirmerSortieEdition(originaux, vide)).toBe(true);
  });

  // Cas voisin où la règle se tait à raison : aucune saisie modifiée (ou saisie ramenée à
  // l'original), inutile de bloquer la sortie par une confirmation.
  it("ne demande pas confirmation quand rien n'a changé", async () => {
    const { doitConfirmerSortieEdition } = await charger();
    const copies = originaux.map((t) => ({ ...t }));

    expect(doitConfirmerSortieEdition(originaux, copies)).toBe(false);
    expect(doitConfirmerSortieEdition([], [])).toBe(false);
  });
});
