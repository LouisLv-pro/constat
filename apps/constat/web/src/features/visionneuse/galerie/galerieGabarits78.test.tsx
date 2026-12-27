// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { construirePageExport } from "../export";
import { SUPPORT_DEMO } from "./donnees";

// Spec 78 : la galerie montre une entrée par gabarit narratif, dans un support au format 2 dont
// chaque diapositive de contenu porte sa `disposition` ; l'export HTML de la galerie contient
// chaque gabarit (titre, messages ou actions, libellés des encadrés).

const GABARITS = ["synthese", "chiffre_heros", "preuve", "comparaison", "recommandation"];
const DISPOSITIONS = [
  "rangee",
  "heros",
  "graphique",
  "graphique_commentaire",
  "graphique_encadres",
  "deux_graphiques",
  "pleine_largeur",
  "actions_leviers",
];
const STRUCTURE = ["couverture", "sommaire", "intercalaire", "conclusion"];

type Brute = Record<string, unknown> & { gabarit: string };

function diapositives(): Brute[] {
  return SUPPORT_DEMO.diapositives as unknown as Brute[];
}

function contenus(): Brute[] {
  return diapositives().filter((d) => !STRUCTURE.includes(d.gabarit));
}

function textes(d: Brute): string[] {
  const points = (d.points as string[] | undefined) ?? [];
  const encadres = (d.encadres as { libelle?: string | null }[] | undefined) ?? [];
  return [
    d.titre as string,
    ...points,
    ...encadres.map((e) => e.libelle).filter((l): l is string => typeof l === "string"),
  ];
}

describe("galerie de la spec 78", () => {
  // Bug attrapé : un gabarit sans entrée de galerie (jamais vu en clair, en sombre ni avec une
  // marque avant la livraison), ou une galerie restée au format 1.
  it("a une diapositive au format 2 pour chacun des cinq gabarits", () => {
    expect((SUPPORT_DEMO as unknown as { format: number }).format).toBe(2);
    const presents = contenus().map((d) => d.gabarit);
    for (const gabarit of GABARITS) {
      expect(presents, gabarit).toContain(gabarit);
    }
    expect(contenus().some((d) => d.gabarit === "preuve" && Array.isArray(d.encadres))).toBe(true);
  });

  // Bug attrapé : une diapositive de contenu sans disposition, que le web placerait par une
  // règle à lui.
  it("donne une disposition connue à chaque diapositive de contenu", () => {
    for (const d of contenus()) {
      expect(DISPOSITIONS, String(d.chemin)).toContain(d.disposition);
    }
  });

  // Bug attrapé : un gabarit aiguillé à l'écran mais oublié par l'export.
  it("exporte chaque gabarit avec ses textes", async () => {
    const html = await construirePageExport(SUPPORT_DEMO, null);

    const exportes = contenus().filter((x) => GABARITS.includes(x.gabarit));
    expect(new Set(exportes.map((d) => d.gabarit)).size).toBe(GABARITS.length);
    for (const d of exportes) {
      for (const texte of textes(d)) {
        expect(html, `${d.gabarit} : ${texte}`).toContain(texte);
      }
    }
  });
});
