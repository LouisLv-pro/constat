// @vitest-environment jsdom
import { describe, expect, it } from "vitest";
import { construirePageExport } from "./export";
import { formaterValeur, texteEcart } from "./format";
import { ZONES_PAR_DISPOSITION } from "./miseEnPage";
import { diapositiveDuTexte } from "./textes";
import type { Support } from "./types";

function supportDe(diapositives: Record<string, unknown>[]): Support {
  return {
    format: 2,
    titre: "Bilan des zones",
    sous_titre: null,
    marque: null,
    diapositives: [{ gabarit: "couverture", chemin: "couverture" }, ...diapositives],
  } as unknown as Support;
}

function contenu(chemin: string, champs: Record<string, unknown>): Record<string, unknown> {
  return {
    gabarit: "preuve",
    chemin,
    titre: "Titre de la diapositive",
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe: false,
    polarite: "HIGHER_IS_BETTER",
    mesure: null,
    graphiques: [],
    ...champs,
  };
}

function chiffre(chemin: string, valeur: number): Record<string, unknown> {
  return {
    chemin,
    analyse: "analyse",
    composition: "chiffre_cle",
    candidates: ["chiffre_cle", "tableau"],
    choisie_par: "regle",
    encodage: { categorie: null, valeurs: ["montant"], serie: null, unites: { montant: null } },
    mise_en_avant: null,
    donnees: { libelle: "Montant", valeur },
  };
}

function courbe(chemin: string, series: string[][]): Record<string, unknown> {
  return {
    chemin,
    analyse: "analyse",
    composition: "courbe",
    candidates: ["courbe", "tableau"],
    choisie_par: "regle",
    encodage: { categorie: "mois", valeurs: ["montant"], serie: null, unites: { montant: null } },
    mise_en_avant: null,
    donnees: {
      categories: ["2026-01", "2026-02"],
      series: series.map((nom, i) => ({
        nom: nom[0],
        valeurs: [100 + i, 120 + i],
      })),
    },
  };
}

const D0 = "sections[0].diapositives[0]";

describe("corrections de la spec 78", () => {
  it("garde la ligne de repère, le surtitre et le commentaire en bas sur une preuve répétée", async () => {
    const support = supportDe([
      contenu(D0, {
        titre: "Les ventes montent",
        cle: true,
        modalite: "Zorglubie",
        repetition: 0,
        disposition: "deux_graphiques",
        commentaire: "Le commentaire reste en bas.",
        graphiques: [chiffre(`${D0}.graphiques[0]`, 100), chiffre(`${D0}.graphiques[1]`, 120)],
      }),
    ]);

    const html = await construirePageExport(support, null);

    expect(html).toContain("Point clé");
    const surtitre = html.indexOf("Zorglubie");
    expect(surtitre).toBeGreaterThanOrEqual(0);
    expect(html.indexOf("Les ventes montent")).toBeGreaterThan(surtitre);
    expect(html).toContain("Le commentaire reste en bas.");
    const zones = ZONES_PAR_DISPOSITION.deux_graphiques;
    expect(html).toContain(`height:${zones.hauteurGraphiqueCommentaire}px`);
  });

  it("dessine sous-titre, commentaire, unités, écart et la flèche colorée du héros", async () => {
    const support = supportDe([
      contenu(D0, {
        gabarit: "synthese",
        titre: "Synthèse des zones",
        sous_titre: "Sous-titre de synthèse",
        commentaire: "Commentaire de synthèse",
        disposition: "rangee",
        graphiques: [],
        encadres: [
          {
            analyse: "a",
            colonne: "m",
            ligne: 1,
            valeur: 3200,
            libelle: "Montant, Nord",
            unite: "€",
          },
          {
            analyse: "a",
            colonne: "m",
            ligne: 2,
            valeur: 1673,
            libelle: "Montant, Est",
            unite: "€",
          },
        ],
        ecart_encadres: { analyse: "a", colonne: "m", valeur: -1527, unite: "€" },
        points: ["Premier message", "Second message"],
      }),
      contenu("sections[0].diapositives[1]", {
        gabarit: "chiffre_heros",
        titre: "Le mois remonte",
        sous_titre: "Sous-titre du héros",
        commentaire: "Commentaire du héros",
        disposition: "heros",
        graphiques: [],
        heros: { valeur: 2089, periode: "2026-04", ecart: 524, evolution_pct: 33.5, unite: "€" },
      }),
      contenu("sections[0].diapositives[2]", {
        gabarit: "chiffre_heros",
        polarite: "LOWER_IS_BETTER",
        titre: "Le coût baisse",
        disposition: "heros",
        graphiques: [],
        heros: { valeur: 12, periode: "2026-04", ecart: 2, evolution_pct: 16.7 },
      }),
      contenu("sections[0].diapositives[3]", {
        gabarit: "recommandation",
        titre: "Deux leviers",
        sous_titre: "Sous-titre de recommandation",
        commentaire: "Commentaire de recommandation",
        disposition: "actions_leviers",
        graphiques: [],
        points: ["Renforcer le Nord", "Relancer l'Est"],
        encadres: [
          {
            analyse: "a",
            colonne: "m",
            ligne: 1,
            valeur: 3200,
            libelle: "Montant, Nord",
            unite: "€",
          },
          {
            analyse: "a",
            colonne: "m",
            ligne: 2,
            valeur: 1673,
            libelle: "Montant, Est",
            unite: "€",
          },
        ],
      }),
    ]);

    const html = await construirePageExport(support, null);

    for (const texte of [
      "Sous-titre de synthèse",
      "Commentaire de synthèse",
      "Sous-titre du héros",
      "Commentaire du héros",
      "Sous-titre de recommandation",
      "Commentaire de recommandation",
      "Premier message",
      "Second message",
      "▲",
      "▼",
      "rgb(0, 112, 243)",
      "rgb(229, 72, 77)",
      "Écart :",
      texteEcart(-1527, "€"),
    ]) {
      expect(html, texte).toContain(texte);
    }
    expect(html).toContain(formaterValeur(3200, "€"));
    expect(html).toContain(formaterValeur(2089, "€"));
  });

  it("lit les étiquettes de Python : légende seulement quand il la demande", async () => {
    const base = {
      titre: "Deux séries",
      disposition: "graphique",
    };
    const avecLegende = supportDe([
      contenu(D0, {
        ...base,
        graphiques: [
          { ...courbe(`${D0}.graphiques[0]`, [["Nord"], ["Sud"]]), etiquettes: "legende" },
        ],
      }),
    ]);
    const avecDirectes = supportDe([
      contenu(D0, {
        ...base,
        graphiques: [
          { ...courbe(`${D0}.graphiques[0]`, [["Nord"], ["Sud"]]), etiquettes: "directes" },
        ],
      }),
    ]);

    const htmlLegende = await construirePageExport(avecLegende, null);
    const htmlDirectes = await construirePageExport(avecDirectes, null);

    expect(htmlLegende).toContain("<ul");
    expect(htmlDirectes).not.toContain("<ul");
  });

  it("dessine deux aires de comparaison sur l'échelle commune", async () => {
    const aire = (chemin: string, valeurs: number[]) => ({
      chemin,
      analyse: "analyse",
      composition: "aire",
      candidates: ["aire", "tableau"],
      choisie_par: "regle",
      encodage: { categorie: "mois", valeurs: ["montant"], serie: null, unites: { montant: null } },
      mise_en_avant: null,
      donnees: { categories: ["2026-01", "2026-02"], series: [{ nom: "Montant", valeurs }] },
    });
    const support = supportDe([
      contenu(D0, {
        gabarit: "comparaison",
        titre: "Comparaison des aires",
        disposition: "deux_graphiques",
        graphiques: [
          aire(`${D0}.graphiques[0]`, [100, 120]),
          aire(`${D0}.graphiques[1]`, [800, 900]),
        ],
        echelle: { min: 0, max: 1000 },
      }),
    ]);

    const html = await construirePageExport(support, null);
    const traces = [...html.matchAll(/<path\b[^>]*\bd="([^"]+)"/g)].map((m) => m[1] ?? "");
    const hauts = traces
      .map((d) => [...d.matchAll(/[ML]\s*[-\d.]+[ ,]([-\d.]+)/g)].map((m) => Number(m[1])))
      .filter((ordonnees) => ordonnees.length > 0)
      .map((ordonnees) => Math.min(...ordonnees));
    expect(hauts.length).toBeGreaterThanOrEqual(2);
    expect((hauts[0] ?? 0) - (hauts[1] ?? 0)).toBeGreaterThan(100);
  });

  it("garde la légende d'une aire à trois séries même avec etiquettes directes", async () => {
    const support = supportDe([
      contenu(D0, {
        titre: "Trois séries",
        disposition: "graphique",
        graphiques: [
          {
            chemin: `${D0}.graphiques[0]`,
            analyse: "analyse",
            composition: "aire",
            candidates: ["aire", "tableau"],
            choisie_par: "regle",
            encodage: {
              categorie: "mois",
              valeurs: ["montant"],
              serie: null,
              unites: { montant: null },
            },
            mise_en_avant: null,
            etiquettes: "directes",
            donnees: {
              categories: ["2026-01", "2026-02"],
              series: [
                { nom: "Nord", valeurs: [1, 2] },
                { nom: "Sud", valeurs: [3, 4] },
                { nom: "Est", valeurs: [5, 6] },
              ],
            },
          },
        ],
      }),
    ]);

    const html = await construirePageExport(support, null);

    expect(html).toContain("<ul");
    for (const nom of ["Nord", "Sud", "Est"]) expect(html, nom).toContain(nom);
  });

  it("donne au graphique d'une preuve à encadrés sa largeur avec ou sans commentaire", async () => {
    const zones = ZONES_PAR_DISPOSITION.graphique_encadres;
    const sans = supportDe([
      contenu(D0, {
        disposition: "graphique_encadres",
        titre: "Sans commentaire",
        graphiques: [chiffre(`${D0}.graphiques[0]`, 3200)],
        encadres: [
          { analyse: "a", colonne: "m", ligne: 1, valeur: 3200, libelle: "Montant, Nord" },
        ],
      }),
    ]);
    const avec = supportDe([
      contenu(D0, {
        disposition: "graphique_encadres",
        titre: "Avec commentaire",
        commentaire: "Le Nord tire le réseau.",
        graphiques: [chiffre(`${D0}.graphiques[0]`, 3200)],
        encadres: [
          { analyse: "a", colonne: "m", ligne: 1, valeur: 3200, libelle: "Montant, Nord" },
        ],
      }),
    ]);

    const htmlSans = await construirePageExport(sans, null);
    const htmlAvec = await construirePageExport(avec, null);

    expect(htmlSans).toContain(`width:${zones.largeurGraphique}px`);
    expect(htmlSans).toContain("Montant, Nord");
    expect(htmlAvec).toContain(`width:${zones.largeurGraphiqueCommentaire}px`);
  });

  it("place les titres et les points à leur chemin, et la largeur du levier vient de la table", () => {
    const support = supportDe([
      contenu(D0, {
        gabarit: "recommandation",
        disposition: "actions_leviers",
        titre: "Deux leviers",
        points: ["Renforcer", "Relancer"],
        encadres: [],
      }),
    ]);

    expect(diapositiveDuTexte(`${D0}.titre`, support.diapositives)).toBe(D0);
    expect(diapositiveDuTexte(`${D0}.points[1]`, support.diapositives)).toBe(D0);
    expect(ZONES_PAR_DISPOSITION.actions_leviers.largeurLevier).toBe(360);
  });
});
