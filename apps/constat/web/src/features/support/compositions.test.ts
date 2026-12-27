import { describe, expect, it } from "vitest";
import type { Diapositive, Graphique } from "@/features/visionneuse/types";
import {
  afficheMenuComposition,
  autresCandidates,
  graphiquesAffiches,
  libelleComposition,
  libelleOrigine,
} from "./compositions";

// Spec 55 : un menu sur un graphique propose ses autres candidates, en libellés lisibles, et dit
// d'où vient le choix (`choisie_par`). Le serveur décide des candidates ; le web les affiche.

function graphique(chemin: string, partiel: Partial<Graphique> = {}): Graphique {
  return {
    chemin,
    analyse: "ventes-par-ville",
    composition: "barres",
    candidates: ["barres", "tableau"],
    choisie_par: "regle",
    encodage: { categorie: "ville", valeurs: ["ca"], serie: null, unites: { ca: "€" } },
    mise_en_avant: null,
    donnees: { categories: ["Lyon"], series: [{ nom: "CA", valeurs: [1] }] },
    ...partiel,
  } as Graphique;
}

describe("libellés", () => {
  it("nomme chaque composition en français", () => {
    expect(libelleComposition("barres_empilees")).toBe("Barres empilées");
    expect(libelleComposition("chiffre_cle")).toBe("Chiffre clé");
    expect(libelleComposition("tableau")).toBe("Tableau");
  });

  // Bug attrapé : une composition d'un lot futur (spec 56) fait planter le menu.
  it("rend telle quelle une composition inconnue", () => {
    // « nuage » n'est plus inconnu depuis la spec 77 : un autre nom d'un lot futur.
    expect(libelleComposition("radar")).toBe("radar");
  });

  it("dit d'où vient le choix", () => {
    expect(libelleOrigine("regle")).toBe("choisi par la règle");
    expect(libelleOrigine("modele")).toBe("choisi par le modèle");
    expect(libelleOrigine("jev")).toBe("choisi par Jev");
    expect(libelleOrigine("utilisateur")).toBe("choisi par toi");
    expect(libelleOrigine("autre")).toBeNull();
  });
});

describe("autresCandidates", () => {
  // Bug attrapé : la composition affichée est proposée, ou l'ordre du serveur est réécrit.
  it("propose les candidates sauf l'affichée, dans l'ordre du serveur", () => {
    const g = graphique("g", {
      composition: "barres_empilees",
      candidates: ["courbe", "barres_empilees", "tableau"],
    });
    expect(autresCandidates(g)).toEqual(["courbe", "tableau"]);
  });

  it("ne propose rien pour un graphique à une seule candidate", () => {
    expect(autresCandidates(graphique("g", { candidates: ["barres"] }))).toEqual([]);
  });
});

describe("afficheMenuComposition", () => {
  // Bug attrapé : un graphique rendu en tableau à la lecture (axe devenu sensible) garde un menu vide.
  it("n'affiche pas le menu d'un graphique rendu en tableau avec la seule candidate tableau", () => {
    const g = graphique("g", { composition: "tableau", candidates: ["tableau"] });
    expect(afficheMenuComposition(g)).toBe(false);
  });

  it("affiche le menu dès qu'une autre composition existe", () => {
    expect(afficheMenuComposition(graphique("g"))).toBe(true);
  });
});

describe("graphiquesAffiches", () => {
  const diapositives: Diapositive[] = [
    { gabarit: "couverture", chemin: "couverture" },
    {
      gabarit: "preuve",
      chemin: "sections[0].diapositives[0]",
      titre: "t",
      sous_titre: null,
      commentaire: null,
      cle: false,
      annexe: false,
      polarite: null,
      mesure: null,
      graphiques: [
        graphique("sections[0].diapositives[0].graphiques[0]"),
        graphique("sections[0].diapositives[0].graphiques[1]"),
      ],
    },
  ];

  it("rend les graphiques de la preuve affichée, aucun ailleurs", () => {
    expect(
      graphiquesAffiches(diapositives, "sections[0].diapositives[0]").map((g) => g.chemin),
    ).toEqual([
      "sections[0].diapositives[0].graphiques[0]",
      "sections[0].diapositives[0].graphiques[1]",
    ]);
    expect(graphiquesAffiches(diapositives, "couverture")).toEqual([]);
    // Sans chemin, la première diapositive est affichée.
    expect(graphiquesAffiches(diapositives, null)).toEqual([]);
  });
});
