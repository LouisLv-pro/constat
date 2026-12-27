import { describe, expect, it } from "vitest";
import {
  COULEUR_ATTENUEE,
  couleurCategorie,
  couleurSens,
  dernierPoint,
  domaineAvecZero,
  entetesGraphiques,
  ecarterEtiquettes,
  graduations,
  largeurAxeValeurs,
  largeurPourLibelles,
  lignesGraphique,
  margeEtiquettesBarres,
  miseEnAvantPresente,
  pasLibelles,
  pointsAMarquer,
  sensContribution,
  tronquer,
} from "./graphiques";

describe("lignes d'un graphique", () => {
  it("rend une ligne par catégorie avec des clés synthétiques, jamais le nom de la série", () => {
    const lignes = lignesGraphique({
      categories: ["Lyon", "Paris"],
      series: [
        { nom: "a.b", valeurs: [1, 2] },
        { nom: "}</style>", valeurs: [3, null] },
      ],
    });
    expect(lignes).toEqual([
      { categorie: "Lyon", s0: 1, s1: 3 },
      { categorie: "Paris", s0: 2, s1: null },
    ]);
  });

  it("remplace une valeur absente ou non finie par null", () => {
    const lignes = lignesGraphique({
      categories: ["a", "b"],
      series: [{ nom: "x", valeurs: [Number.NaN] }],
    });
    expect(lignes.map((l) => l.s0)).toEqual([null, null]);
  });
});

describe("mise en avant", () => {
  it("garde la couleur de la catégorie citée et atténue les autres", () => {
    expect(couleurCategorie("Lyon", "Lyon", "var(--chart-1)")).toBe("var(--chart-1)");
    expect(couleurCategorie("Paris", "Lyon", "var(--chart-1)")).toBe(COULEUR_ATTENUEE);
    expect(couleurCategorie("Paris", null, "var(--chart-1)")).toBe("var(--chart-1)");
  });

  it("ignore une mise en avant absente des catégories", () => {
    expect(miseEnAvantPresente(["Lyon"], "Lille")).toBeNull();
    expect(miseEnAvantPresente(["Lyon"], "Lyon")).toBe("Lyon");
  });
});

describe("sens d'une contribution", () => {
  it("lit le signe à travers la polarité", () => {
    expect(sensContribution(5, "HIGHER_IS_BETTER")).toBe("favorable");
    expect(sensContribution(-5, "HIGHER_IS_BETTER")).toBe("defavorable");
    expect(sensContribution(5, "LOWER_IS_BETTER")).toBe("defavorable");
    expect(sensContribution(-5, "LOWER_IS_BETTER")).toBe("favorable");
    expect(sensContribution(5, "NEUTRAL_CATEGORICAL")).toBe("neutre");
    expect(sensContribution(5, "TARGET_BASED")).toBe("neutre");
    expect(sensContribution(-5, "TARGET_BASED")).toBe("neutre");
    expect(sensContribution(5, null)).toBe("neutre");
    expect(sensContribution(0, "HIGHER_IS_BETTER")).toBe("neutre");
  });

  it("prend une couleur de sens, jamais une couleur de série", () => {
    expect(couleurSens(5, "HIGHER_IS_BETTER")).toBe("var(--color-trend-favorable)");
    expect(couleurSens(-5, "HIGHER_IS_BETTER")).toBe("var(--color-trend-unfavorable)");
    expect(couleurSens(null, "HIGHER_IS_BETTER")).toBe("var(--color-trend-neutral)");
  });
});

describe("axes et points", () => {
  it("inclut zéro et laisse de la place aux étiquettes des deux côtés", () => {
    const [min, max] = domaineAvecZero([-20, 80, null]);
    expect(min).toBeLessThan(-20);
    expect(max).toBeGreaterThan(80);
    expect(domaineAvecZero([10, 20])[0]).toBe(0);
    expect(domaineAvecZero([-10, -20])[1]).toBe(0);
  });

  it("marque tous les points d'une courte série, et les seuls points isolés d'une longue", () => {
    expect(pointsAMarquer([1, 2, null, 4]).size).toBe(3);
    const longue = Array.from({ length: 30 }, (_, i) =>
      i === 10 || i === 9 || i === 11 ? null : i,
    );
    longue[10] = 5;
    expect([...pointsAMarquer(longue)]).toEqual([10]);
  });

  it("gradue un axe par pas ronds qui encadrent les valeurs", () => {
    expect(graduations([12, 87])).toEqual([0, 20, 40, 60, 80, 100]);
    expect(graduations([1020, 1180])).toEqual([1000, 1050, 1100, 1150, 1200]);
    expect(graduations([30, 40], 5, true)[0]).toBe(0);
    const negatives = graduations([-35, 20], 5, true);
    expect(negatives[0]).toBeLessThanOrEqual(-35);
    expect(negatives.at(-1)).toBeGreaterThanOrEqual(20);
    expect(graduations([null, null]).length).toBeGreaterThan(1);
  });

  it("écarte des étiquettes trop proches en gardant leur ordre et les bornes", () => {
    expect(ecarterEtiquettes([100, 104, 300], 18, 0, 400)).toEqual([100, 118, 300]);
    expect(ecarterEtiquettes([395, 390], 18, 0, 400)).toEqual([400, 382]);
  });

  it("espace les libellés d'un axe chargé pour qu'ils ne se chevauchent pas", () => {
    expect(pasLibelles(21, 568, 82)).toBe(4);
    expect(pasLibelles(5, 568, 82)).toBe(1);
    expect(pasLibelles(60, 900, 82)).toBe(6);
  });

  it("coupe un libellé trop long par des points de suspension, laisse un court intact", () => {
    expect(tronquer("Clermont-Ferrand", 9)).toBe("Clermont…");
    expect(tronquer("Lyon", 9)).toBe("Lyon");
  });

  it("trouve le dernier point non nul d'une série", () => {
    expect(dernierPoint([1, 2, null])).toBe(1);
    expect(dernierPoint([null, null])).toBe(-1);
  });
});

describe("en-têtes des graphiques d'une preuve", () => {
  const a = { analyse: "ventes_par-region", noms: ["Chiffre d'affaires"] };
  const b = { analyse: "ventes_par_mois", noms: ["Chiffre d'affaires"] };

  it("un seul graphique : la mesure, sinon le nom de sa série unique", () => {
    expect(entetesGraphiques([a], "Ventes")).toEqual(["Ventes"]);
    expect(entetesGraphiques([a], null)).toEqual(["Chiffre d'affaires"]);
    expect(entetesGraphiques([{ analyse: "x", noms: ["a", "b"] }], null)).toEqual([null]);
  });

  it("deux graphiques de même mesure : chacun porte le nom lisible de son analyse", () => {
    expect(entetesGraphiques([a, b], "Ventes")).toEqual(["Ventes par region", "Ventes par mois"]);
    expect(entetesGraphiques([a, b], null)).toEqual(["Ventes par region", "Ventes par mois"]);
  });

  it("deux graphiques de même mesure : le libellé de l'analyse passe avant son id", () => {
    const avecLibelle = { ...a, libelle: "CA cumulé par ville" };
    expect(entetesGraphiques([avecLibelle, b], "Ventes")).toEqual([
      "CA cumulé par ville",
      "Ventes par mois",
    ]);
    // Libellé vide ou nul : le nom lisible de l'analyse.
    expect(
      entetesGraphiques(
        [
          { ...a, libelle: "  " },
          { ...b, libelle: null },
        ],
        null,
      ),
    ).toEqual(["Ventes par region", "Ventes par mois"]);
  });

  it("deux libellés identiques : le nom lisible des analyses", () => {
    expect(
      entetesGraphiques(
        [
          { ...a, libelle: "CA" },
          { ...b, libelle: "CA" },
        ],
        null,
      ),
    ).toEqual(["Ventes par region", "Ventes par mois"]);
  });

  it("un nom de série qui n'est que l'id de l'analyse n'est jamais affiché tel quel", () => {
    const g2023 = { analyse: "ca-par-ville-2023", noms: ["ca-par-ville-2023"], libelle: null };
    const g2024 = { analyse: "ca-par-ville-2024", noms: ["ca-par-ville-2024"], libelle: null };
    expect(entetesGraphiques([g2023, g2024], null)).toEqual([
      "Ca par ville 2023",
      "Ca par ville 2024",
    ]);
    expect(
      entetesGraphiques(
        [
          { ...g2023, libelle: "CA par ville, 2023" },
          { ...g2024, libelle: "CA par ville, 2024" },
        ],
        null,
      ),
    ).toEqual(["CA par ville, 2023", "CA par ville, 2024"]);
    // Description qui répète l'id (cas du support d'essai) : le nom lisible, pas l'id brut.
    expect(
      entetesGraphiques(
        [
          { ...g2023, libelle: "ca-par-ville-2023" },
          { ...g2024, libelle: "ca-par-ville-2024" },
        ],
        null,
      ),
    ).toEqual(["Ca par ville 2023", "Ca par ville 2024"]);
    // Libellés identiques : le nom lisible, pas l'id brut.
    expect(
      entetesGraphiques(
        [
          { ...g2023, libelle: "CA par ville" },
          { ...g2024, libelle: "CA par ville" },
        ],
        null,
      ),
    ).toEqual(["Ca par ville 2023", "Ca par ville 2024"]);
  });

  it("un libellé ne remplace pas une mesure qui distingue déjà les deux graphiques", () => {
    const marge = { analyse: "marge", noms: ["Marge"], libelle: "Marge par ville" };
    expect(entetesGraphiques([{ ...a, libelle: "CA par ville" }, marge], null)).toEqual([
      "Chiffre d'affaires",
      "Marge",
    ]);
    expect(entetesGraphiques([{ ...a, libelle: "CA par ville" }], null)).toEqual([
      "Chiffre d'affaires",
    ]);
  });

  it("deux graphiques de mesures différentes gardent leur mesure", () => {
    expect(entetesGraphiques([a, { analyse: "marge", noms: ["Marge"] }], null)).toEqual([
      "Chiffre d'affaires",
      "Marge",
    ]);
  });
});

describe("largeur réservée aux libellés", () => {
  it("suit le plus long libellé, entre un plancher et un plafond", () => {
    expect(largeurPourLibelles(["1", "300 k EUR"], 10, 0, 5, 1000)).toBe(90);
    expect(largeurPourLibelles([], 10, 0, 5, 1000)).toBe(5);
    expect(largeurPourLibelles(["x"], 10, 0, 50, 1000)).toBe(50);
    expect(largeurPourLibelles(["x".repeat(100)], 10, 0, 5, 200)).toBe(200);
  });

  it("réserve à l'axe de quoi écrire « 300 k EUR » en entier", () => {
    expect(largeurAxeValeurs(["300 k EUR"])).toBeGreaterThan(largeurAxeValeurs(["300 k"]));
    expect(largeurAxeValeurs(["300 k EUR"])).toBeGreaterThanOrEqual(9 * 6.6);
    expect(largeurAxeValeurs(["0"])).toBe(40);
    expect(largeurAxeValeurs(["x".repeat(60)])).toBe(120);
  });

  it("réserve à droite des barres la place de « 170,4 k EUR »", () => {
    expect(margeEtiquettesBarres(["170,4 k EUR"])).toBeGreaterThanOrEqual(11 * 7.4);
    expect(margeEtiquettesBarres(["3"])).toBeLessThan(margeEtiquettesBarres(["170,4 k EUR"]));
  });
});
