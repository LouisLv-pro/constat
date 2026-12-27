import { describe, expect, it } from "vitest";
import {
  cheminAction,
  cheminTextePreuve,
  cheminTitreIntercalaire,
  cheminTitreSection,
  diapositiveDuTexte,
} from "./textes";
import type { Diapositive } from "./types";

// Spec 55 : cliquer un texte ouvre son champ par son chemin, et le focus d'un champ affiche sa
// diapositive par son chemin (plus d'égalité de texte ni de numéro supposé).

function preuve(chemin: string, annexe = false): Diapositive {
  return {
    gabarit: "preuve",
    chemin,
    titre: "t",
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe,
    polarite: null,
    mesure: null,
    graphiques: [],
  };
}

// Deux sections, une annexe (gardée à son chemin de demande, après la conclusion).
const DEUX_SECTIONS: Diapositive[] = [
  { gabarit: "couverture", chemin: "couverture" },
  { gabarit: "sommaire", chemin: "sommaire", sections: ["Ventes", "Coûts"] },
  { gabarit: "intercalaire", chemin: "sections[0]", titre: "Ventes" },
  preuve("sections[0].diapositives[0]"),
  { gabarit: "intercalaire", chemin: "sections[1]", titre: "Coûts" },
  preuve("sections[1].diapositives[0]"),
  { gabarit: "conclusion", chemin: "conclusion", actions: ["a", "b"] },
  { gabarit: "intercalaire", chemin: "annexes", titre: "Annexes" },
  preuve("sections[0].diapositives[1]", true),
];

// Une section : ni sommaire ni intercalaire.
const UNE_SECTION: Diapositive[] = [
  { gabarit: "couverture", chemin: "couverture" },
  preuve("sections[0].diapositives[0]"),
  preuve("sections[0].diapositives[1]"),
  { gabarit: "conclusion", chemin: "conclusion", actions: ["a"] },
];

describe("chemins des textes affichés", () => {
  // Bug attrapé : le sommaire ou l'intercalaire pointent vers un autre chemin que celui de
  // `lire_textes`, ou l'intercalaire « Annexes » (ajouté par le code) devient modifiable.
  it("donne à chaque texte d'une diapositive le chemin de la demande", () => {
    expect(cheminTitreSection(1)).toBe("sections[1].titre");
    expect(cheminTitreIntercalaire("sections[1]")).toBe("sections[1].titre");
    expect(cheminTitreIntercalaire("annexes")).toBeNull();
    expect(cheminTextePreuve("sections[0].diapositives[1]", "commentaire")).toBe(
      "sections[0].diapositives[1].commentaire",
    );
    expect(cheminAction(2)).toBe("conclusion[2]");
  });
});

describe("diapositiveDuTexte", () => {
  // Bug attrapé : `conclusion[0]` (sans point) retombe sur la couverture, comme le ferait un
  // simple retrait du dernier segment.
  it("mène le titre à la couverture et une action à la conclusion", () => {
    expect(diapositiveDuTexte("titre", DEUX_SECTIONS)).toBe("couverture");
    expect(diapositiveDuTexte("sous_titre", DEUX_SECTIONS)).toBe("couverture");
    expect(diapositiveDuTexte("conclusion[1]", DEUX_SECTIONS)).toBe("conclusion");
  });

  it("mène un champ de preuve à sa diapositive, annexe comprise", () => {
    expect(diapositiveDuTexte("sections[1].diapositives[0].titre", DEUX_SECTIONS)).toBe(
      "sections[1].diapositives[0]",
    );
    expect(diapositiveDuTexte("sections[0].diapositives[1].commentaire", DEUX_SECTIONS)).toBe(
      "sections[0].diapositives[1]",
    );
  });

  // Bug attrapé : sans intercalaire (une section), le titre de section n'ouvre rien ou ouvre la
  // couverture.
  it("mène le titre d'une section à son intercalaire, sinon à sa première diapositive", () => {
    expect(diapositiveDuTexte("sections[1].titre", DEUX_SECTIONS)).toBe("sections[1]");
    expect(diapositiveDuTexte("sections[0].titre", UNE_SECTION)).toBe(
      "sections[0].diapositives[0]",
    );
  });

  it("ne rend rien pour un texte qu'aucune diapositive ne montre", () => {
    expect(diapositiveDuTexte("sections[3].diapositives[0].titre", DEUX_SECTIONS)).toBeNull();
    expect(diapositiveDuTexte("sections[2].titre", UNE_SECTION)).toBeNull();
    expect(diapositiveDuTexte("autre", DEUX_SECTIONS)).toBeNull();
  });
});
