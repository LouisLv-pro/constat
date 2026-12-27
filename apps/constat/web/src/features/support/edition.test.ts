import { describe, expect, it } from "vitest";
import { modificationsChangees } from "./edition";

// Spec 15 : « Publier » n'envoie que les textes changés (`modificationsChangees`). Le clic dans la
// diapositive passe par son chemin (spec 55, `features/visionneuse/textes.test.ts`).

const textes = [
  { chemin: "titre", texte: "Bilan des ventes" },
  { chemin: "sections[0].diapositives[0].titre", texte: "Paris mène les ventes" },
  { chemin: "sections[0].diapositives[0].commentaire", texte: "Paris fait 420,\n loin devant." },
  { chemin: "sections[0].diapositives[1].titre", texte: "Le CA reste stable" },
];

describe("modificationsChangees", () => {
  it("ne rend rien quand aucun texte n'a changé", () => {
    expect(
      modificationsChangees(
        textes,
        textes.map((t) => ({ ...t })),
      ),
    ).toEqual([]);
  });

  it("ne rend que le texte changé", () => {
    const saisies = textes.map((t) =>
      t.chemin === "sections[0].diapositives[0].titre"
        ? { ...t, texte: "Paris devance Lyon et Lille" }
        : { ...t },
    );

    expect(modificationsChangees(textes, saisies)).toEqual([
      { chemin: "sections[0].diapositives[0].titre", texte: "Paris devance Lyon et Lille" },
    ]);
  });

  it("rend un texte vidé avec un texte vide", () => {
    const saisies = textes.map((t) =>
      t.chemin === "sections[0].diapositives[0].commentaire" ? { ...t, texte: "" } : { ...t },
    );

    expect(modificationsChangees(textes, saisies)).toEqual([
      { chemin: "sections[0].diapositives[0].commentaire", texte: "" },
    ]);
  });

  it("ne rend pas un texte réécrit à l'identique", () => {
    const saisies = textes.map((t) => ({ chemin: t.chemin, texte: `${t.texte}` }));

    expect(modificationsChangees(textes, saisies)).toEqual([]);
  });

  it("rend plusieurs textes changés", () => {
    const saisies = textes.map((t) =>
      t.chemin === "titre" || t.chemin === "sections[0].diapositives[1].titre"
        ? { ...t, texte: `${t.texte} (revu)` }
        : { ...t },
    );

    expect(modificationsChangees(textes, saisies)).toEqual([
      { chemin: "titre", texte: "Bilan des ventes (revu)" },
      { chemin: "sections[0].diapositives[1].titre", texte: "Le CA reste stable (revu)" },
    ]);
  });
});
