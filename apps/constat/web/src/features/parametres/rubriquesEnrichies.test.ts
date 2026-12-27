// Spec 13 : rail groupé « Projet » et « Harnais », recherche, lien direct, fenêtre sans projet.
import { describe, expect, it } from "vitest";
import { filtrerRubriques, regrouper, rubriqueInitiale, rubriquesDisponibles } from "./rubriques";

// Données d'essai dans l'ordre de la structure cible (rubriques livrées à ce jour).
const rubriques = [
  {
    id: "donnees",
    libelle: "Données",
    groupe: "Projet",
    motsCles: ["sources", "contrat", "relations"],
  },
  { id: "glossaire", libelle: "Glossaire", groupe: "Projet", motsCles: ["termes", "notes"] },
  { id: "marque", libelle: "Marque", groupe: "Projet", motsCles: ["couleur", "logo", "police"] },
  { id: "memoire", libelle: "Mémoire", groupe: "Projet", motsCles: ["notes retenues"] },
  {
    id: "general",
    libelle: "Général",
    groupe: "Harnais",
    motsCles: ["modèle", "budget", "tokens", "plafonds", "seuils"],
  },
  { id: "cles", libelle: "Clés", groupe: "Harnais", motsCles: ["api", "secrets", "openrouter"] },
  { id: "a-propos", libelle: "À propos", groupe: "Harnais", motsCles: ["versions", "duckdb"] },
];

const ids = (liste: { id: string }[]) => liste.map((r) => r.id);

describe("regrouper (rail groupé)", () => {
  it("rend les rubriques sous « Projet » puis « Harnais », dans l'ordre de la structure cible", () => {
    const groupes = regrouper(rubriques);

    expect(groupes.map((g) => g.groupe)).toEqual(["Projet", "Harnais"]);
    expect(ids(groupes[0]?.rubriques ?? [])).toEqual(["donnees", "glossaire", "marque", "memoire"]);
    expect(ids(groupes[1]?.rubriques ?? [])).toEqual(["general", "cles", "a-propos"]);
  });

  it("ne rend pas un groupe dont aucune rubrique ne reste après la recherche", () => {
    const groupes = regrouper(filtrerRubriques(rubriques, "tokens"));

    expect(groupes.map((g) => g.groupe)).toEqual(["Harnais"]);
    expect(ids(groupes[0]?.rubriques ?? [])).toEqual(["general"]);
  });
});

describe("filtrerRubriques", () => {
  it("trouve une rubrique par son nom", () => {
    expect(ids(filtrerRubriques(rubriques, "Marque"))).toEqual(["marque"]);
  });

  it("trouve une rubrique par un mot-clé (« couleur » donne Marque, « tokens » donne Général)", () => {
    expect(ids(filtrerRubriques(rubriques, "couleur"))).toEqual(["marque"]);
    expect(ids(filtrerRubriques(rubriques, "tokens"))).toEqual(["general"]);
  });

  it("ignore la casse", () => {
    expect(ids(filtrerRubriques(rubriques, "MARQUE"))).toEqual(["marque"]);
    expect(ids(filtrerRubriques(rubriques, "ToKeNs"))).toEqual(["general"]);
  });

  it("ignore les accents de la recherche et ceux du nom", () => {
    expect(ids(filtrerRubriques(rubriques, "general"))).toEqual(["general"]);
    expect(ids(filtrerRubriques(rubriques, "memoire"))).toEqual(["memoire"]);
    expect(ids(filtrerRubriques(rubriques, "a propos"))).toEqual(["a-propos"]);
  });

  it("ignore les accents d'un mot-clé", () => {
    expect(ids(filtrerRubriques(rubriques, "modele"))).toEqual(["general"]);
  });

  it("ignore un accent présent dans la recherche mais pas dans le nom", () => {
    const sansAccent = [{ id: "cles", libelle: "Cles", groupe: "Harnais", motsCles: [] }];

    expect(ids(filtrerRubriques(sansAccent, "Clés"))).toEqual(["cles"]);
  });

  it("trouve sur un début de mot", () => {
    expect(ids(filtrerRubriques(rubriques, "budg"))).toEqual(["general"]);
  });

  it("garde l'ordre de déclaration quand plusieurs rubriques répondent", () => {
    // « notes » est un mot-clé du Glossaire et de la Mémoire.
    expect(ids(filtrerRubriques(rubriques, "notes"))).toEqual(["glossaire", "memoire"]);
  });

  it("rend toutes les rubriques pour une recherche vide ou faite d'espaces", () => {
    expect(ids(filtrerRubriques(rubriques, ""))).toEqual(ids(rubriques));
    expect(ids(filtrerRubriques(rubriques, "   "))).toEqual(ids(rubriques));
  });

  it("ignore les espaces autour de la recherche", () => {
    expect(ids(filtrerRubriques(rubriques, "  couleur  "))).toEqual(["marque"]);
  });

  it("rend une liste vide quand rien ne répond (le rail dit « Aucune rubrique »)", () => {
    expect(filtrerRubriques(rubriques, "zzzz-introuvable")).toEqual([]);
  });

  it("ne cherche pas dans l'identifiant ni le groupe", () => {
    expect(filtrerRubriques(rubriques, "harnais")).toEqual([]);
  });
});

describe("rubriquesDisponibles (sans projet ouvert)", () => {
  it("ne propose que les rubriques du harnais sans projet ouvert", () => {
    expect(ids(rubriquesDisponibles(rubriques, false))).toEqual(["general", "cles", "a-propos"]);
  });

  it("propose toutes les rubriques quand un projet est ouvert", () => {
    expect(ids(rubriquesDisponibles(rubriques, true))).toEqual(ids(rubriques));
  });

  it("sans projet, le rail n'a que le groupe « Harnais »", () => {
    const groupes = regrouper(rubriquesDisponibles(rubriques, false));

    expect(groupes.map((g) => g.groupe)).toEqual(["Harnais"]);
  });

  it("sans projet, la fenêtre s'ouvre sur la première rubrique du harnais", () => {
    expect(rubriqueInitiale(rubriquesDisponibles(rubriques, false), null)?.id).toBe("general");
  });

  it("sans projet, une rubrique de projet demandée retombe sur la première du harnais", () => {
    expect(rubriqueInitiale(rubriquesDisponibles(rubriques, false), "marque")?.id).toBe("general");
  });

  it("sans projet, une rubrique du harnais demandée est ouverte", () => {
    expect(rubriqueInitiale(rubriquesDisponibles(rubriques, false), "cles")?.id).toBe("cles");
  });
});

describe("rubriqueInitiale (lien direct)", () => {
  it("ouvre la rubrique demandée par un lien direct", () => {
    expect(rubriqueInitiale(rubriques, "a-propos")?.id).toBe("a-propos");
  });

  it("retombe sur la première rubrique disponible pour une rubrique inconnue", () => {
    expect(rubriqueInitiale(rubriques, "inconnue")?.id).toBe("donnees");
  });

  it("retombe sur la première rubrique disponible pour un identifiant vide", () => {
    expect(rubriqueInitiale(rubriques, "")?.id).toBe("donnees");
  });

  it("ne rend rien quand aucune rubrique n'est disponible", () => {
    expect(rubriqueInitiale([], "general")).toBeUndefined();
  });
});
