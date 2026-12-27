// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { construirePageExport } from "./export";
import { formaterNombre, libelleCategorie, texteEvolution } from "./format";
import { GEOMETRIE, zonesPreuve } from "./miseEnPage";
import type { Support } from "./types";

// Spec 78 : chaque gabarit narratif se dessine depuis un support au format 2, tel que
// `lire_support` le rend, et la page exportée le contient. Un support au format 1 se dessine
// comme avant : géométrie de `zonesPreuve`.
//
// Formes que la spec ne fixe pas et que ces tests fixent (mêmes que test_spec_78.py) :
// - un encadré lu porte `{analyse, colonne, ligne, valeur, libelle}` ;
// - `chiffre_heros` porte `heros: {valeur, periode, ecart, evolution_pct}` ;
// - `comparaison` porte `echelle: {min, max}`, commune aux deux graphiques.

const D0 = "sections[0].diapositives[0]";

const COUVERTURE = { gabarit: "couverture", chemin: "couverture" };

function contenu(diapositive: Record<string, unknown>): Record<string, unknown> {
  return {
    chemin: D0,
    titre: "Titre de la diapositive",
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe: false,
    polarite: "HIGHER_IS_BETTER",
    mesure: null,
    graphiques: [],
    ...diapositive,
  };
}

function supportDe(diapositive: Record<string, unknown>, format: 1 | 2 = 2): Support {
  return {
    format,
    titre: "Bilan des zones",
    sous_titre: null,
    marque: null,
    diapositives: [COUVERTURE, contenu(diapositive)],
  } as unknown as Support;
}

function barres(chemin: string, valeurs: number[], analyse = "par-zone"): Record<string, unknown> {
  return {
    chemin,
    analyse,
    composition: "courbe",
    candidates: ["courbe", "tableau"],
    choisie_par: "regle",
    encodage: { categorie: "mois", valeurs: ["montant"], serie: null, unites: { montant: null } },
    mise_en_avant: null,
    donnees: {
      categories: ["2026-01", "2026-02", "2026-03", "2026-04"],
      series: [{ nom: "Montant", valeurs }],
    },
  };
}

function encadre(ligne: number, valeur: number | null, libelle: string): Record<string, unknown> {
  return { analyse: "par-zone", colonne: "montant", ligne, valeur, libelle };
}

const SYNTHESE = supportDe({
  gabarit: "synthese",
  disposition: "rangee",
  titre: "Le réseau tient ses ventes",
  encadres: [
    encadre(1, 3200, "Montant, Nordqx"),
    encadre(2, 2422, "Montant, Sudqx"),
    encadre(3, 1673, "Montant, Estqx"),
  ],
  points: ["Nordqx mène le réseau", "Le dernier mois remonte"],
});

const HEROS = supportDe({
  gabarit: "chiffre_heros",
  disposition: "heros",
  titre: "Le dernier mois remonte",
  heros: { valeur: 2089, periode: "2026-04", ecart: 524, evolution_pct: 33.5 },
});

const PREUVE_ENCADRES = supportDe({
  gabarit: "preuve",
  disposition: "graphique_encadres",
  titre: "Nordqx mène les zones",
  commentaire: "Le Nord tire le réseau.",
  graphiques: [{ ...barres(`${D0}.graphiques[0]`, [772, 824, 711, 893]), etiquettes: "directes" }],
  encadres: [encadre(1, 3200, "Montant, Nordqx")],
});

const COMPARAISON = supportDe({
  gabarit: "comparaison",
  disposition: "deux_graphiques",
  titre: "Le Nord pèse moitié moins que le réseau",
  graphiques: [
    {
      ...barres(`${D0}.graphiques[0]`, [1748, 1893, 1565, 2089], "mensuel"),
      etiquettes: "directes",
    },
    {
      ...barres(`${D0}.graphiques[1]`, [772, 824, 711, 893], "mensuel-nord"),
      etiquettes: "directes",
    },
  ],
  echelle: { min: 0, max: 2500 },
});

const RECOMMANDATION = supportDe({
  gabarit: "recommandation",
  disposition: "actions_leviers",
  titre: "Deux leviers pour le trimestre",
  points: ["Renforcer Nordqx", "Relancer Estqx"],
  encadres: [encadre(1, 3200, "Montant, Nordqx"), encadre(3, 1673, "Montant, Estqx")],
});

function occurrences(texte: string, motif: string): number {
  return texte.split(motif).length - 1;
}

/** Ordonnée du point le plus haut de chaque courbe dessinée (`path` de recharts). */
function sommetsDesCourbes(html: string): number[] {
  const traces = html.match(/<path\b[^>]*id="recharts-line[^>]*>/g) ?? [];
  return traces.map((balise) => {
    const d = /\sd="([^"]*)"/.exec(balise)?.[1] ?? "";
    const ordonnees = [...d.matchAll(/[ML]\s*[-\d.]+[ ,]([-\d.]+)/g)].map((m) => Number(m[1]));
    return Math.min(...ordonnees);
  });
}

describe("export HTML des gabarits de la spec 78", () => {
  // Bug attrapé : `synthese` non aiguillée dans `Diapositive.tsx` (rien dessiné), ou les
  // encadrés sans leur valeur ni leur libellé.
  it("dessine la synthèse : chaque encadré (valeur et libellé) et chaque message", async () => {
    const html = await construirePageExport(SYNTHESE, null);

    for (const texte of [
      "Le réseau tient ses ventes",
      "Nordqx mène le réseau",
      "Le dernier mois remonte",
      "Montant, Nordqx",
      "Montant, Estqx",
      formaterNombre(3200),
      formaterNombre(1673),
    ]) {
      expect(html, texte).toContain(texte);
    }
  });

  // Bug attrapé : le héros sans sa variation ni sa période (un nombre seul, sans repère).
  it("dessine le chiffre héros avec sa variation et sa période", async () => {
    const html = await construirePageExport(HEROS, null);

    expect(html).toContain(formaterNombre(2089));
    expect(html).toContain(texteEvolution(33.5));
    expect(html.includes("2026-04") || html.includes(libelleCategorie("2026-04"))).toBe(true);
  });

  // Bug attrapé : les encadrés d'une preuve perdus (seul le graphique dessiné).
  it("dessine la preuve, son graphique et ses encadrés", async () => {
    const html = await construirePageExport(PREUVE_ENCADRES, null);

    expect(html).toContain("Le Nord tire le réseau.");
    expect(html).toContain("Montant, Nordqx");
    expect(html).toContain(formaterNombre(3200));
    expect(occurrences(html, "<svg")).toBeGreaterThanOrEqual(1);
  });

  // Bug attrapé : chaque graphique de la comparaison calcule son propre axe (le Nord, de 711 à
  // 893, monterait aussi haut que le réseau) au lieu de lire `echelle`.
  it("dessine les deux graphiques de la comparaison sur l'échelle commune", async () => {
    const html = await construirePageExport(COMPARAISON, null);

    const [reseau, nord] = sommetsDesCourbes(html);
    expect(reseau).toBeDefined();
    expect(nord).toBeDefined();
    // Sur 0 à 2500, le sommet du Nord (893) est bien plus bas que celui du réseau (2089).
    expect((nord ?? 0) - (reseau ?? 0)).toBeGreaterThan(100);
  });

  // Bug attrapé : les actions sans leur levier, ou les leviers dans le désordre.
  it("dessine chaque action face à son levier, dans l'ordre", async () => {
    const html = await construirePageExport(RECOMMANDATION, null);

    const renforcer = html.indexOf("Renforcer Nordqx");
    const relancer = html.indexOf("Relancer Estqx");
    expect(renforcer).toBeGreaterThanOrEqual(0);
    expect(relancer).toBeGreaterThan(renforcer);
    expect(html.indexOf(formaterNombre(3200))).toBeGreaterThan(-1);
    expect(html.indexOf(formaterNombre(1673))).toBeGreaterThan(-1);
    expect(html.indexOf("Montant, Estqx")).toBeGreaterThan(renforcer);
  });
});

describe("support au format 1", () => {
  // Bug attrapé : la table des dispositions appliquée à un support sans `disposition` (une
  // version déjà publiée change de mise en page).
  it("se dessine comme avant la spec 78", async () => {
    const support = supportDe(
      {
        gabarit: "preuve",
        titre: "Nordqx mène les zones",
        commentaire: "Le Nord tire le réseau.",
        graphiques: [barres(`${D0}.graphiques[0]`, [772, 824, 711, 893])],
      },
      1,
    );

    const html = await construirePageExport(support, null);

    const zones = zonesPreuve(1, true);
    expect(html).toContain(`width:${zones.largeur}px;height:${zones.hauteur}px`);
    expect(html).toContain(`width:${GEOMETRIE.colonneCommentaire}px;height:${zones.hauteur}px`);
    expect(html).toContain(`viewBox="0 0 ${zones.largeur} ${zones.hauteurDessin}"`);
  });
});
