import { describe, expect, it } from "vitest";
import { champsInitiaux, corrections, type TexteARevoir } from "./textesARevoir";

// Spec 14 : après « Rejouer », chaque texte à revoir a son champ modifiable. « Rejouer avec ces
// textes » envoie les corrections `{ chemin: texte }`. Seuls les textes changés partent : un texte
// intact envoyé en correction deviendrait « saisi » et ne serait plus bloqué (décision 0006).

const textes: TexteARevoir[] = [
  { chemin: "sections[0].diapositives[0].titre", texte: "Lyon fait 310", nombres: ["310"] },
  { chemin: "conclusion[0]", texte: "Porter Lille à 180", nombres: ["180"] },
];

describe("champsInitiaux", () => {
  it("donne un champ par texte, prérempli par le texte à revoir", () => {
    expect(champsInitiaux(textes)).toEqual({
      "sections[0].diapositives[0].titre": "Lyon fait 310",
      "conclusion[0]": "Porter Lille à 180",
    });
  });

  it("ne donne aucun champ sans texte à revoir", () => {
    expect(champsInitiaux([])).toEqual({});
  });
});

describe("corrections", () => {
  it("renvoie le texte saisi pour chaque chemin réécrit", () => {
    const saisies = {
      "sections[0].diapositives[0].titre": "Lyon fait 400",
      "conclusion[0]": "Porter Lille à 200",
    };

    expect(corrections(textes, saisies)).toEqual(saisies);
  });

  it("n'envoie pas un texte laissé tel quel", () => {
    const saisies = { ...champsInitiaux(textes), "conclusion[0]": "Soutenir Lille" };

    expect(corrections(textes, saisies)).toEqual({ "conclusion[0]": "Soutenir Lille" });
  });

  it("ne renvoie rien si aucun champ n'a changé", () => {
    expect(corrections(textes, champsInitiaux(textes))).toEqual({});
  });

  it("ignore une saisie dont le chemin n'est pas dans la liste", () => {
    const saisies = { ...champsInitiaux(textes), "sections[0].diapositives[0].analyse": "autre" };

    expect(corrections(textes, saisies)).toEqual({});
  });

  it("garde un chemin absent des saisies comme inchangé", () => {
    expect(corrections(textes, { "conclusion[0]": "Soutenir Lille" })).toEqual({
      "conclusion[0]": "Soutenir Lille",
    });
  });
});
