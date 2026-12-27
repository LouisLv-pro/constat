// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { construirePageExport } from "./export";
import type { Support } from "./types";

// Spec 86 : `Barres` passe `encodage.decimales` de chaque colonne à la valeur et à
// l'étiquette ; l'étiquette passe en notation compacte dès SEUIL_COMPACT. Sans `decimales`
// (version d'avant), le dessin reste celui d'avant.

const CHEMIN = "sections[0].diapositives[0]";
const QUATRE_MONTANTS = [1_461_000, 1_489_000, 1_512_400, 1_538_000];

function supportDe(graphique: Record<string, unknown>): Support {
  return {
    format: 1,
    titre: "Bilan régional",
    sous_titre: null,
    marque: null,
    diapositives: [
      {
        gabarit: "preuve",
        chemin: CHEMIN,
        titre: "La Bretagne pèse 12,7 %",
        sous_titre: null,
        commentaire: null,
        cle: false,
        annexe: false,
        polarite: null,
        mesure: null,
        graphiques: [
          {
            chemin: `${CHEMIN}.graphiques[0]`,
            analyse: "par-region",
            composition: "barres",
            candidates: ["barres", "barres_classees", "anneau", "tableau"],
            choisie_par: "regle",
            mise_en_avant: null,
            ...graphique,
          },
        ],
      },
    ],
  } as unknown as Support;
}

async function texteDe(graphique: Record<string, unknown>): Promise<string> {
  const html = await construirePageExport(supportDe(graphique), null);
  return html.replace(/<[^>]+>/g, " ");
}

function montants(decimales?: Record<string, number>): Record<string, unknown> {
  return {
    encodage: {
      categorie: "magasin",
      valeurs: ["ca"],
      serie: null,
      unites: { ca: "€" },
      ...(decimales ? { decimales } : {}),
    },
    donnees: {
      categories: ["M00", "M01", "M02", "M03"],
      series: [{ nom: "CA", valeurs: QUATRE_MONTANTS }],
    },
  };
}

describe("barres et decimales (spec 86)", () => {
  // Bug attrapé : `Barres` ne lit pas `encodage.decimales` ; les
  // quatre barres portent « 1,5 M € ».
  it("écrit des étiquettes distinctes en bout de barre avec decimales 2", async () => {
    const texte = await texteDe(montants({ ca: 2 }));

    for (const attendu of [/1,46\s*M\s*€/, /1,49\s*M\s*€/, /1,51\s*M\s*€/, /1,54\s*M\s*€/]) {
      expect(texte).toMatch(attendu);
    }
    expect(texte).not.toMatch(/1,5\s*M\s*€/);
  });

  // Bug attrapé : l'étiquette d'un montant écrite en entier (« 1 527 000 € ») ou sans ses
  // décimales (« 1,5 M € » pour la Bretagne et la Provence).
  it("écrit l'étiquette de montant en notation compacte avec ses décimales", async () => {
    const texte = await texteDe({
      encodage: {
        categorie: "region",
        valeurs: ["part_ca_pct"],
        serie: null,
        unites: { part_ca_pct: "%", ca: "€" },
        etiquette: "ca",
        decimales: { part_ca_pct: 1, ca: 2 },
      },
      donnees: {
        categories: ["Bretagne", "Normandie", "Alsace", "Corse", "Provence"],
        series: [{ nom: "Part du CA", valeurs: [12.7, 31.3, 24.5, 19, 12.5] }],
        etiquettes: [1_527_000, 3_763_000, 2_945_000, 2_284_000, 1_503_000],
      },
    });

    expect(texte).toMatch(/12,7\s*%\s*\(1,53\s*M\s*€\)/);
    expect(texte).toMatch(/12,5\s*%\s*\(1,5\s*M\s*€\)/);
    expect(texte).not.toMatch(/1\s527\s000/);
  });

  // Bug attrapé : une version publiée avant la spec qui change d'aspect (un défaut de
  // `decimales` appliqué quand le champ manque).
  it("dessine un ancien encodage sans decimales comme avant", async () => {
    const texte = await texteDe(montants());

    expect(texte.match(/1,5\s*M\s*€/g)?.length).toBe(4);
  });
});

describe("étiquette d'un ancien support (relecture de la spec 86)", () => {
  // Bug attrapé : l'étiquette d'un support publié avant la spec passe en notation compacte.
  it("écrit l'étiquette en entier sans decimales", async () => {
    const texte = await texteDe({
      encodage: {
        categorie: "region",
        valeurs: ["part_ca_pct"],
        serie: null,
        unites: { part_ca_pct: "%", ca: "€" },
        etiquette: "ca",
      },
      donnees: {
        categories: ["Bretagne", "Normandie"],
        series: [{ nom: "Part du CA", valeurs: [12.7, 31.3] }],
        etiquettes: [1_527_000, 3_763_000],
      },
    });

    expect(texte).toMatch(/1\s527\s000\s*€/);
    expect(texte).not.toMatch(/1,5\s*M/);
  });
});
