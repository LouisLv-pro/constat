// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { construirePageExport } from "./export";
import type { Support } from "./types";

// Spec 76 : l'export HTML sérialise l'arbre monté. Une diapositive en anneau ou en aire garde ses
// `path` (et leur tracé `d`) dans la page exportée. Une composition inconnue du web retombe
// sur des barres, qui ont aussi des `path` : les tests reconnaissent donc l'anneau à ses six
// secteurs aux couleurs de la palette (« Autres » en `series-muted`) et l'aire à ses surfaces
// remplies, sans largeur ni hauteur de rectangle et sans dégradé.

const CHEMIN = "sections[0].diapositives[0]";

function supportDe(graphique: Record<string, unknown>): Support {
  return {
    format: 1,
    titre: "Ventes 2026",
    sous_titre: null,
    marque: null,
    diapositives: [
      {
        gabarit: "preuve",
        chemin: CHEMIN,
        titre: "Le Nord porte les ventes",
        sous_titre: null,
        commentaire: null,
        cle: false,
        annexe: false,
        polarite: "HIGHER_IS_BETTER",
        mesure: "CA",
        graphiques: [
          {
            chemin: `${CHEMIN}.graphiques[0]`,
            analyse: "ca-par-region",
            choisie_par: "modele",
            mise_en_avant: null,
            ...graphique,
          },
        ],
      },
    ],
  } as unknown as Support;
}

const ANNEAU = supportDe({
  composition: "anneau",
  candidates: ["barres", "barres_classees", "anneau", "tableau"],
  encodage: { categorie: "region", valeurs: ["ca"], serie: null, unites: { ca: "k€" } },
  donnees: {
    categories: ["Nord", "Est", "Sud", "Ouest", "Centre", "Autres"],
    series: [{ nom: "CA", valeurs: [800, 700, 600, 500, 400, 600] }],
    parts_pct: [22.2, 19.4, 16.7, 13.9, 11.1, 16.7],
  },
});

const AIRE = supportDe({
  composition: "aire",
  candidates: ["courbe", "barres_empilees", "aire", "tableau"],
  encodage: {
    categorie: "mois",
    valeurs: ["ca"],
    serie: "canal",
    unites: { Web: "k€", Magasin: "k€" },
  },
  donnees: {
    categories: ["2026-01", "2026-02", "2026-03", "2026-04"],
    series: [
      { nom: "Web", valeurs: [310, 290, 330, 350] },
      { nom: "Magasin", valeurs: [120, 140, 110, 150] },
    ],
  },
});

/** Les balises `<path …>` de la page qui portent un tracé. */
function chemins(html: string): string[] {
  return (html.match(/<path\b[^>]*>/g) ?? []).filter((balise) => /\sd="M/.test(balise));
}

function remplissage(balise: string): string | null {
  return /\sfill="([^"]*)"/.exec(balise)?.[1] ?? null;
}

describe("export HTML d'une diapositive en anneau ou en aire", () => {
  it("garde les six secteurs de l'anneau, cinq couleurs de la palette et « Autres » atténué", async () => {
    const html = await construirePageExport(ANNEAU, null);

    const fonds = chemins(html)
      .map(remplissage)
      .filter((f): f is string => f !== null);
    const palette = fonds.filter((f) => /--chart-[1-5]\b/.test(f));
    const attenues = fonds.filter((f) => f.includes("--color-series-muted"));
    expect(new Set(palette).size).toBe(5);
    expect(attenues.length).toBeGreaterThanOrEqual(1);
    expect(palette.length + attenues.length).toBeGreaterThanOrEqual(6);
  });

  it("garde une surface remplie par série de l'aire, sans dégradé", async () => {
    const html = await construirePageExport(AIRE, null);

    const surfaces = chemins(html).filter((balise) => {
      const fond = remplissage(balise);
      return (
        fond !== null && fond !== "none" && !/\swidth="/.test(balise) && !/\sheight="/.test(balise)
      );
    });
    expect(surfaces.length).toBeGreaterThanOrEqual(2);
    for (const surface of surfaces) {
      expect(remplissage(surface)).not.toMatch(/url\(/);
    }
    expect(html).not.toMatch(/<linearGradient/i);
  });
});
