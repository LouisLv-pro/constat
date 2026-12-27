// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { construirePageExport } from "./export";
import type { Support } from "./types";

// Spec 77 : les quatre compositions nouvelles (`pente`, `carte_chaleur`, `petits_multiples`,
// `nuage`) se dessinent dans la page exportée, et une diapositive répétée y porte sa `modalite`
// en surtitre, au-dessus du titre écrit par le modèle. Une composition inconnue du web retombe
// sur des barres, qui lisent `donnees.categories` et `series` : ces données n'en ont pas, les
// tests reconnaissent donc chaque composition à ses libellés et à ses marques (cases, points).

const CHEMIN = "sections[0].diapositives[0]";

function supportDe(
  graphique: Record<string, unknown>,
  diapositive: Record<string, unknown> = {},
): Support {
  return {
    format: 2,
    titre: "Ventes 2026",
    sous_titre: null,
    marque: null,
    diapositives: [
      {
        gabarit: "preuve",
        chemin: CHEMIN,
        titre: "Les ventes se resserrent",
        sous_titre: null,
        commentaire: null,
        cle: false,
        annexe: false,
        polarite: "HIGHER_IS_BETTER",
        mesure: "CA",
        ...diapositive,
        graphiques: [
          {
            chemin: `${CHEMIN}.graphiques[0]`,
            analyse: "ca-par-zone",
            choisie_par: "modele",
            mise_en_avant: null,
            ...graphique,
          },
        ],
      },
    ],
  } as unknown as Support;
}

function balises(html: string, nom: string): string[] {
  return html.match(new RegExp(`<${nom}\\b[^>]*>`, "g")) ?? [];
}

function remplies(html: string, nom: string): string[] {
  return balises(html, nom).filter((b) => {
    const fond = /\sfill="([^"]*)"/.exec(b)?.[1];
    return fond !== undefined && fond !== "none" && fond !== "transparent";
  });
}

const PENTE = supportDe({
  composition: "pente",
  candidates: ["courbe", "tableau", "pente"],
  encodage: { categorie: "mois", valeurs: ["ca"], serie: "zone", unites: { ca: "k€" } },
  donnees: {
    debut: "2026-01",
    fin: "2026-06",
    lignes: [
      { categorie: "Zorglub", debut: 120, fin: 140 },
      { categorie: "Qwxtown", debut: 110, fin: 90 },
      { categorie: "Plxland", debut: 60, fin: 75 },
    ],
  },
});

const CARTE = supportDe({
  composition: "carte_chaleur",
  candidates: ["courbe", "tableau", "carte_chaleur"],
  encodage: { categorie: "mois", valeurs: ["ca"], serie: "canal", unites: { ca: "k€" } },
  donnees: {
    lignes: ["2026-01", "2026-02", "2026-03"],
    colonnes: ["Webqx", "Magqx"],
    valeurs: [
      [10, 40],
      [25, null],
      [30, 5],
    ],
    min: 5,
    max: 40,
  },
});

const MULTIPLES = supportDe({
  composition: "petits_multiples",
  candidates: ["courbe", "tableau", "petits_multiples"],
  encodage: { categorie: "mois", valeurs: ["ca"], serie: "zone", unites: { ca: "k€" } },
  donnees: {
    categories: ["2026-01", "2026-02", "2026-03"],
    panneaux: [
      { nom: "Zorglub", valeurs: [1000, 900, 950] },
      { nom: "Qwxtown", valeurs: [10, 12, 8] },
      { nom: "Plxland", valeurs: [400, 420, 410] },
    ],
    min: 8,
    max: 1000,
  },
});

const NUAGE = supportDe({
  composition: "nuage",
  candidates: ["barres_courbe", "tableau", "nuage"],
  encodage: {
    categorie: "ville",
    valeurs: ["ca", "marge"],
    serie: null,
    unites: { ca: "k€", marge: "%" },
  },
  donnees: {
    points: [
      { libelle: "Vxqa", x: 420, y: 12.5 },
      { libelle: "Vxqb", x: 310, y: 15 },
      { libelle: "Kwya", x: 180, y: 9 },
      { libelle: "Kwyb", x: 150, y: 11 },
      { libelle: "Snra", x: 90, y: 7.5 },
    ],
  },
});

describe("export HTML des compositions de la spec 77", () => {
  // Bug attrapé : `pente` non aiguillée dans `Graphique.tsx` (retombe sur des barres vides).
  it("dessine la pente avec ses deux périodes et chaque catégorie", async () => {
    const html = await construirePageExport(PENTE, null);

    for (const texte of ["2026-01", "2026-06", "Zorglub", "Qwxtown", "Plxland"]) {
      expect(html, texte).toContain(texte);
    }
    expect(balises(html, "line").length + balises(html, "path").length).toBeGreaterThanOrEqual(3);
  });

  // Bug attrapé : la carte sans ses cases, ou une case absente dessinée comme une valeur.
  it("dessine une case remplie par valeur présente de la carte de chaleur", async () => {
    const html = await construirePageExport(CARTE, null);

    for (const texte of ["2026-01", "2026-03", "Webqx", "Magqx"]) {
      expect(html, texte).toContain(texte);
    }
    expect(remplies(html, "rect").length).toBeGreaterThanOrEqual(5);
  });

  // Bug attrapé : un seul panneau, ou les panneaux fusionnés en une courbe à trois séries.
  it("dessine un panneau par modalité des petits multiples", async () => {
    const html = await construirePageExport(MULTIPLES, null);

    for (const nom of ["Zorglub", "Qwxtown", "Plxland"]) {
      expect(html, nom).toContain(nom);
    }
    const traces = [...balises(html, "path"), ...balises(html, "polyline")].filter((b) =>
      /\s(d|points)="[^"]+"/.test(b),
    );
    expect(traces.length).toBeGreaterThanOrEqual(3);
  });

  // Bug attrapé : le nuage dessiné en barres, ou des points perdus à l'export.
  it("dessine un point par ligne du nuage", async () => {
    const html = await construirePageExport(NUAGE, null);

    expect(balises(html, "circle").length).toBeGreaterThanOrEqual(5);
    expect(html).toContain("Vxqa");
  });
});

describe("export HTML d'une diapositive répétée", () => {
  // Bug attrapé : la modalité perdue (trois diapositives au même titre, indiscernables), ou
  // écrite dans le titre au lieu du surtitre.
  it("montre la modalité au-dessus du titre, titre inchangé", async () => {
    const support = supportDe(
      {
        composition: "courbe",
        candidates: ["courbe", "tableau"],
        encodage: { categorie: "mois", valeurs: ["ca"], serie: null, unites: { ca: "k€" } },
        donnees: {
          categories: ["2026-01", "2026-02", "2026-03"],
          series: [{ nom: "CA", valeurs: [155, 145, 135] }],
        },
      },
      { modalite: "Zorglubie", repetition: 0 },
    );

    const html = await construirePageExport(support, null);

    const surtitre = html.indexOf("Zorglubie");
    const titre = html.indexOf("Les ventes se resserrent");
    expect(surtitre).toBeGreaterThanOrEqual(0);
    expect(titre).toBeGreaterThan(surtitre);
    expect(html).not.toContain("Zorglubie Les ventes se resserrent");
  });
});
