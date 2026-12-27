// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { construirePageExport } from "./export";
import type { Support } from "./types";

// Spec 76, corrections de relecture : l'anneau colore les parts nommées par rang hors
// « Autres », seule « Autres » passe en series-muted ; l'étiquette de part affiche un
// pourcentage avec son signe.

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

function fonds(html: string): string[] {
  return [...html.matchAll(/<path\b[^>]*\sfill="([^"]*)"[^>]*>/g)]
    .map((m) => m[1] ?? "")
    .filter((f) => f !== "none");
}

describe("corrections de la spec 76", () => {
  it("colore les parts nommées de l'anneau par rang hors « Autres », seule « Autres » atténuée", async () => {
    const html = await construirePageExport(
      supportDe({
        composition: "anneau",
        candidates: ["barres", "barres_classees", "anneau", "tableau"],
        encodage: { categorie: "region", valeurs: ["ca"], serie: null, unites: { ca: "€" } },
        donnees: {
          categories: ["autres", "A", "B", "C", "D", "E"],
          series: [{ nom: "CA", valeurs: [100, 200, 300, 400, 500, 600] }],
          parts_pct: [4.8, 9.5, 14.3, 19.0, 23.8, 28.6],
        },
      }),
      null,
    );

    const teintes = fonds(html).filter((f) => /--chart-[1-5]\b/.test(f));
    const attenues = fonds(html).filter((f) => f.includes("--color-series-muted"));
    expect(teintes).toHaveLength(5);
    expect(new Set(teintes).size).toBe(5);
    expect(attenues).toHaveLength(1);
  });

  it("affiche l'étiquette de part en pourcentage après la valeur d'une barre", async () => {
    const html = await construirePageExport(
      supportDe({
        composition: "barres_classees",
        candidates: ["barres", "barres_classees", "anneau", "tableau"],
        encodage: {
          categorie: "region",
          valeurs: ["ca"],
          serie: null,
          unites: { ca: "€", part: "%" },
          etiquette: "part",
        },
        donnees: {
          categories: ["Nord", "Est", "Sud"],
          series: [{ nom: "CA", valeurs: [520, 310, 170] }],
          etiquettes: [52, 31, 17],
        },
      }),
      null,
    );

    const texte = html.replace(/<[^>]+>/g, " ");
    expect(texte).toMatch(/520\s*€\s*\(52\s+%\)/);
    expect(texte).toMatch(/310\s*€\s*\(31\s+%\)/);
    expect(texte).not.toContain("0,52");
  });
});
