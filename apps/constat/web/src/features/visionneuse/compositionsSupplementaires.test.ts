import { describe, expect, it } from "vitest";
import { flecheEcart, texteEcart, texteEvolution } from "./format";
import {
  deuxLignes,
  graduations,
  graduationsAlignees,
  nomsDesSeries,
  positionsCascade,
  sensAtteinte,
} from "./graphiques";
import type { DonneesCascade, Graphique } from "./types";

// Spec 57 : logique pure des quatre compositions de plus. Le serveur calcule les valeurs ; le web
// ne fait que placer (cascade, axes) et formater (écart, évolution).

const ESPACE_INSECABLE = String.fromCharCode(0xa0);
const ESPACE_FINE = String.fromCharCode(0x202f);
const sansEspaces = (texte: string) =>
  texte.replaceAll(ESPACE_INSECABLE, " ").replaceAll(ESPACE_FINE, " ").replaceAll("−", "-");

function cascade(
  depart: number | null,
  etapes: (number | null)[],
  arrivee: number | null,
): DonneesCascade {
  return {
    depart: { libelle: "2025", valeur: depart },
    etapes: etapes.map((valeur, i) => ({ categorie: `Poste ${i + 1}`, valeur })),
    arrivee: { libelle: "2026", valeur: arrivee },
  };
}

describe("positions d'une cascade", () => {
  it("fait partir les deux totaux de zéro et flotter chaque étape depuis le niveau atteint", () => {
    const barres = positionsCascade(cascade(100, [30, -20], 110));
    expect(barres.map((b) => [b.bas, b.haut])).toEqual([
      [0, 100],
      [100, 130],
      [110, 130],
      [0, 110],
    ]);
    expect(barres.map((b) => b.fin)).toEqual([100, 130, 110, 110]);
    expect(barres.map((b) => b.total)).toEqual([true, false, false, true]);
  });

  it("place une contribution négative sous le niveau précédent, haut au niveau de départ", () => {
    const [, etape] = positionsCascade(cascade(500, [-120], 380));
    expect(etape).toMatchObject({ bas: 380, haut: 500, fin: 380, valeur: -120 });
  });

  it("dessine un total d'arrivée inférieur au départ tel que le serveur le donne", () => {
    // Somme des étapes : -300 ; le serveur arrondit l'arrivée à 1 698 (tolérance de la spec).
    const barres = positionsCascade(cascade(2000, [-250, 80, -130], 1698));
    const arrivee = barres.at(-1);
    expect(arrivee).toMatchObject({ libelle: "2026", bas: 0, haut: 1698, valeur: 1698 });
    expect(barres[3]).toMatchObject({ bas: 1700, haut: 1830, fin: 1700 });
  });

  it("donne des clés uniques même quand une étape porte le libellé d'un total", () => {
    const donnees = cascade(10, [1, 2], 13);
    donnees.etapes[0] = { categorie: "2025", valeur: 1 };
    const cles = positionsCascade(donnees).map((b) => b.cle);
    expect(new Set(cles).size).toBe(cles.length);
  });

  it("garde une étape absente plate au niveau courant, sans valeur", () => {
    const [, absente, suivante] = positionsCascade(cascade(50, [null, 5], 55));
    expect(absente).toMatchObject({ bas: 50, haut: 50, fin: 50, valeur: null });
    expect(suivante).toMatchObject({ bas: 50, haut: 55 });
  });

  it("place un total négatif sous zéro", () => {
    const [depart] = positionsCascade(cascade(-40, [], -40));
    expect(depart).toMatchObject({ bas: -40, haut: 0 });
  });
});

describe("libellé de colonne sur deux lignes", () => {
  it("coupe entre deux mots plutôt que de tronquer", () => {
    expect(deuxLignes("Neuf mois 2025", 10)).toEqual(["Neuf mois", "2025"]);
    expect(deuxLignes("Hygiène et beauté", 11)).toEqual(["Hygiène et", "beauté"]);
  });

  it("garde un libellé court entier et tronque ce qui ne tient pas en deux lignes", () => {
    expect(deuxLignes("Textile", 10)).toEqual(["Textile"]);
    expect(deuxLignes("Électroménager", 10)).toEqual(["Électromé…"]);
    expect(deuxLignes("Fruits et légumes de saison", 10)).toEqual(["Fruits et", "légumes d…"]);
  });
});

describe("sens d'un réalisé face à son objectif", () => {
  it("plus haut est mieux : atteint dès que le réalisé égale l'objectif", () => {
    expect(sensAtteinte(100, 100, "HIGHER_IS_BETTER")).toBe("favorable");
    expect(sensAtteinte(101, 100, "HIGHER_IS_BETTER")).toBe("favorable");
    expect(sensAtteinte(99, 100, "HIGHER_IS_BETTER")).toBe("defavorable");
  });

  it("plus bas est mieux : atteint tant que le réalisé ne dépasse pas l'objectif", () => {
    expect(sensAtteinte(100, 100, "LOWER_IS_BETTER")).toBe("favorable");
    expect(sensAtteinte(80, 100, "LOWER_IS_BETTER")).toBe("favorable");
    expect(sensAtteinte(120, 100, "LOWER_IS_BETTER")).toBe("defavorable");
  });

  it("reste neutre sans polarité orientée ou sans l'une des deux valeurs", () => {
    expect(sensAtteinte(120, 100, "TARGET_BASED")).toBe("neutre");
    expect(sensAtteinte(120, 100, "NEUTRAL_CATEGORICAL")).toBe("neutre");
    expect(sensAtteinte(120, 100, null)).toBe("neutre");
    expect(sensAtteinte(null, 100, "HIGHER_IS_BETTER")).toBe("neutre");
    expect(sensAtteinte(100, null, "LOWER_IS_BETTER")).toBe("neutre");
  });
});

describe("écart et évolution d'un indicateur", () => {
  it("signe l'écart et l'écrit avec son unité", () => {
    expect(sansEspaces(texteEcart(118_600, "€"))).toBe("+118 600 €");
    expect(sansEspaces(texteEcart(-0.3, "jours"))).toBe("-0,3 jours");
  });

  it("signe l'évolution en pourcentage, aux décimales de `format.ts`", () => {
    expect(sansEspaces(texteEvolution(8.51))).toBe("+8,51 %");
    expect(sansEspaces(texteEvolution(-12.04))).toBe("-12 %");
  });

  it("écrit « – » quand l'évolution ou l'écart manque, sans unité", () => {
    expect(texteEvolution(null)).toBe("–");
    expect(texteEcart(null, "€")).toBe("–");
  });

  it("double le signe d'une flèche, pour ne pas reposer sur la couleur seule", () => {
    expect(flecheEcart(12)).toBe("▲");
    expect(flecheEcart(-3)).toBe("▼");
    expect(flecheEcart(0)).toBe("=");
    expect(flecheEcart(null)).toBe("");
  });
});

describe("second axe d'un graphique à deux axes", () => {
  it("a autant de graduations que le premier et encadre toutes ses valeurs", () => {
    const gauche = graduations([1_302_400, 1_688_200, 1_198_700], 5, true);
    const valeurs = [30.8, 29.4, 32.4, 31.8];
    const droite = graduationsAlignees(valeurs, gauche.length);
    expect(droite).toHaveLength(gauche.length);
    expect(droite[0]).toBeLessThanOrEqual(29.4);
    expect(droite.at(-1)).toBeGreaterThanOrEqual(32.4);
  });

  it("garde un pas constant et rond", () => {
    const ticks = graduationsAlignees([28.1, 34.9], 6);
    const pas = ticks.map((t, i) =>
      i === 0 ? null : Number((t - (ticks[i - 1] ?? 0)).toFixed(9)),
    );
    expect(new Set(pas.slice(1)).size).toBe(1);
    expect([1, 2, 2.5, 5]).toContain(pas[1]);
  });

  it("élargit le pas quand le premier ne couvre pas les valeurs", () => {
    // De 0 à 99 en 2 intervalles : un pas de 50 couvre jusqu'à 100.
    expect(graduationsAlignees([0, 99], 3)).toEqual([0, 50, 100]);
    expect(graduationsAlignees([1, 99], 3)).toEqual([0, 50, 100]);
  });
});

describe("noms des séries pour les en-têtes", () => {
  const commun = {
    chemin: "g",
    analyse: "a",
    candidates: [],
    choisie_par: "regle",
    encodage: { categorie: null, valeurs: [], serie: null, unites: {} },
    mise_en_avant: null,
  } as const;

  it("lit les séries de `barres_courbe`", () => {
    const graphique = {
      ...commun,
      composition: "barres_courbe",
      donnees: {
        categories: ["2026-01"],
        series: [
          { nom: "CA", valeurs: [1] },
          { nom: "Marge", valeurs: [2] },
        ],
      },
    } as unknown as Graphique;
    expect(nomsDesSeries(graphique)).toEqual(["CA", "Marge"]);
  });

  // Bug attrapé : l'en-tête lisait `donnees.series` d'une cascade et faisait planter la preuve.
  it("ne lit aucune série d'un indicateur, d'une cascade ou d'un réalisé", () => {
    for (const composition of ["kpi_tendance", "cascade", "realise_objectif"]) {
      const graphique = { ...commun, composition, donnees: {} } as unknown as Graphique;
      expect(nomsDesSeries(graphique)).toEqual([]);
    }
  });
});
