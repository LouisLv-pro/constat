// @vitest-environment jsdom
import { render } from "@testing-library/react";
import { cloneElement } from "react";
import { LineChart } from "recharts";
import { describe, expect, it } from "vitest";
import { ChartContainer } from "@/components/ui/chart";
import { hauteurLogique } from "@/features/chat/affichages";
import { Graphique } from "./composants/Graphique";
import { RenduStatique, contenuInfobulle } from "./composants/rendu";
import { construirePageExport } from "./export";
import type { Echelle, Support, Graphique as TypeGraphique } from "./types";

// Spec 113 : axe numérique, escalier, bande, repères, diagonale et intervalles. Le dessin est celui
// de l'export (taille fixe, sans mesure du navigateur). Les positions se comparent entre elles : un
// tracé juste a ses points à leur valeur, pas à égale distance.

const CHEMIN = "sections[0].diapositives[0]";

/** Le graphique seul, monté comme pour l'export. */
function dessin(graphique: Record<string, unknown>, echelle: Echelle | null = null): HTMLElement {
  const lu = {
    chemin: CHEMIN,
    analyse: "survie",
    choisie_par: "regle",
    mise_en_avant: null,
    candidates: ["courbe", "tableau"],
    ...graphique,
  } as unknown as TypeGraphique;
  return render(
    <RenduStatique value={true}>
      <Graphique
        graphique={lu}
        mesure={null}
        polarite={null}
        largeur={900}
        hauteur={400}
        echelle={echelle}
      />
    </RenduStatique>,
  ).container;
}

/** Le texte de la page HTML exportée pour ce graphique. */
async function texteExporte(graphique: Record<string, unknown>): Promise<string> {
  const support = {
    format: 2,
    titre: "Survie",
    sous_titre: null,
    marque: null,
    diapositives: [
      {
        gabarit: "preuve",
        chemin: CHEMIN,
        titre: "La survie baisse",
        sous_titre: null,
        commentaire: null,
        cle: false,
        annexe: false,
        polarite: null,
        mesure: null,
        graphiques: [
          {
            chemin: `${CHEMIN}.graphiques[0]`,
            analyse: "survie",
            choisie_par: "regle",
            mise_en_avant: null,
            candidates: ["courbe", "escalier", "tableau"],
            ...graphique,
          },
        ],
      },
    ],
  } as unknown as Support;
  return (await construirePageExport(support, null)).replace(/<[^>]+>/g, " ");
}

const encodage = { categorie: "mois", valeurs: ["survie"], serie: null, unites: { survie: "%" } };
const survie = {
  categories: ["0", "3", "12"],
  series: [{ nom: "Survie", valeurs: [100, 90, 60] }],
};
const axe = { valeurs: [0, 3, 12], libelle: "Suivi", unite: "mois" };

/** Le tracé de la première série. */
function trace(page: HTMLElement): string {
  return page.querySelector(".recharts-line-curve")?.getAttribute("d") ?? "";
}

/** Les abscisses des commandes d'un tracé, dans l'ordre. */
function abscisses(d: string): number[] {
  return [...d.matchAll(/[ML](-?[\d.]+),/g)].map((m) => Number(m[1]));
}

describe("courbe sur un axe numérique", () => {
  // Bug attrapé : les points posés à égale distance, comme des périodes : 12 mois à côté de 3.
  it("place chaque point à sa valeur et nomme l'axe", () => {
    const page = dessin({ composition: "courbe", encodage, donnees: { ...survie, axe } });

    const [a = 0, b = 0, c = 0] = abscisses(trace(page));
    expect((c - a) / (b - a)).toBeCloseTo(4, 1);
    expect(page.textContent).toContain("Suivi (mois)");
  });

  // Bug attrapé (vraie courbe ROC, 2026-12-26) : « Taux faux positifs (%) (%) ».
  it("n'écrit pas deux fois une unité que le libellé porte déjà", () => {
    const pct = { ...axe, libelle: "Taux faux positifs (%)", unite: "%" };
    const page = dessin({ composition: "courbe", encodage, donnees: { ...survie, axe: pct } });

    expect(page.textContent).toContain("Taux faux positifs (%)");
    expect(page.textContent).not.toContain("(%) (%)");
  });

  // Bug attrapé : une version d'avant la spec, sans `axe`, dessinée sur un axe numérique vide.
  it("garde des périodes à égale distance quand les données n'ont pas d'axe", () => {
    const page = dessin({ composition: "courbe", encodage, donnees: survie });

    const [a = 0, b = 0, c = 0] = abscisses(trace(page));
    expect((c - a) / (b - a)).toBeCloseTo(2, 1);
  });

  // Bug attrapé : `escalier` non aiguillé, dessiné en ligne droite entre deux valeurs.
  it("tient chaque valeur jusqu'à la suivante en escalier", () => {
    const droite = trace(dessin({ composition: "courbe", encodage, donnees: { ...survie, axe } }));
    const marches = trace(
      dessin({ composition: "escalier", encodage, donnees: { ...survie, axe } }),
    );

    // Deux points de plus : un coin par marche.
    expect(abscisses(marches).length).toBe(abscisses(droite).length + 2);
  });
});

describe("deux groupes aux abscisses différentes", () => {
  const donnees = {
    categories: ["1", "2", "3", "4", "5", "6"],
    series: [
      { nom: "A", valeurs: [0.9, null, 0.8, null, 0.6, null] },
      { nom: "B", valeurs: [null, 0.95, null, 0.7, null, 0.5] },
    ],
    axe: { valeurs: [1, 2, 3, 4, 5, 6], libelle: "Mois", unite: null, relie: true },
  };
  const long = { ...encodage, serie: "groupe" };

  // Bug attrapé : aucune ligne entre les dates d'événement d'un Kaplan-Meier, seulement des points.
  it.each(["courbe", "escalier"])("relie les points de chaque groupe (%s)", (composition) => {
    const page = dessin({ composition, encodage: long, donnees });

    const traces = [...page.querySelectorAll(".recharts-line-curve")];
    expect(traces).toHaveLength(2);
    for (const t of traces) {
      expect(abscisses(t.getAttribute("d") ?? "").length).toBeGreaterThanOrEqual(3);
      expect(t.getAttribute("d")?.match(/M/g)).toHaveLength(1);
    }
  });

  // Bug attrapé : la bande de chaque groupe interrompue aux dates de l'autre : aucune aire visible.
  it.each(["courbe", "escalier"])("relie aussi la bande de chaque groupe (%s)", (composition) => {
    const bandes = [
      {
        serie: 0,
        bas: [0.8, null, 0.7, null, 0.5, null],
        haut: [0.95, null, 0.9, null, 0.7, null],
      },
      { serie: 1, bas: [null, 0.9, null, 0.6, null, 0.4], haut: [null, 1, null, 0.8, null, 0.6] },
    ];
    const page = dessin({ composition, encodage: long, donnees: { ...donnees, bandes } });

    const aires = [...page.querySelectorAll(".recharts-area-area")];
    expect(aires).toHaveLength(2);
    for (const aire of aires) {
      const xs = abscisses(aire.getAttribute("d") ?? "");
      expect(Math.max(...xs) - Math.min(...xs)).toBeGreaterThan(400);
    }
  });

  // Bug attrapé : relier aussi le trou d'une colonne ordinaire : une valeur absente devient une pente.
  it("laisse un trou quand la série n'est pas un groupe", () => {
    const page = dessin({
      composition: "courbe",
      encodage,
      donnees: {
        ...donnees,
        series: [{ nom: "A", valeurs: [0.9, 0.8, null, 0.7, 0.6, 0.5] }],
        axe: { valeurs: donnees.axe.valeurs, libelle: "Mois", unite: null },
      },
    });

    expect(trace(page).match(/M/g)).toHaveLength(2);
  });
});

describe("infobulle", () => {
  // Bug attrapé : « Suivi : – » : le composant shadcn ne transmet qu'un libellé de texte.
  it("écrit la valeur de l'axe numérique", () => {
    const Contenu = contenuInfobulle(
      (v) => String(v),
      (x) => `Suivi : ${x} mois`,
    );
    const page = render(
      <ChartContainer config={{ s0: { label: "Survie" } }}>
        <LineChart data={[]}>
          {cloneElement(Contenu, {
            active: true,
            label: 12,
            payload: [{ name: "Survie", dataKey: "s0", value: 60, payload: { x: 12 } }],
          } as object)}
        </LineChart>
      </ChartContainer>,
    ).container;

    expect(page.textContent).toContain("Suivi : 12 mois");
  });
});

describe("bande, repères et diagonale", () => {
  // Bug attrapé : la bande oubliée, ou prolongée jusqu'à zéro sur l'historique sans bornes.
  it("dessine la bande seulement où les deux bornes existent", () => {
    const page = dessin({
      composition: "courbe",
      encodage,
      donnees: {
        ...survie,
        axe,
        bandes: [{ serie: 0, bas: [null, 80, 45], haut: [null, 95, 75] }],
      },
    });

    const aire = page.querySelector(".recharts-area-area")?.getAttribute("d") ?? "";
    const debut = abscisses(trace(page))[0] ?? 0;
    expect(abscisses(aire).length).toBeGreaterThanOrEqual(4);
    expect(Math.min(...abscisses(aire))).toBeGreaterThan(debut);
  });

  // Bug attrapé : un seuil hors des valeurs tombe hors du cadre, donc invisible.
  it("garde un repère dans le cadre, avec sa valeur", () => {
    const page = dessin({
      composition: "courbe",
      encodage,
      donnees: { ...survie, axe, reperes: [{ libelle: "Seuil", valeur: 20 }] },
    });

    const trait = page.querySelector(".recharts-reference-line line");
    expect(page.textContent).toContain("Seuil : 20");
    expect(Number(trait?.getAttribute("y1"))).toBeGreaterThan(0);
  });

  // Bug attrapé : deux axes aux bornes différentes : la diagonale ne sépare plus rien.
  it("va d'un coin à l'autre du nuage, un point juste tombant dessus", () => {
    const page = dessin({
      composition: "nuage",
      encodage: {
        categorie: "moteur",
        valeurs: ["reel", "predit"],
        serie: null,
        unites: { reel: null, predit: null },
      },
      donnees: {
        points: [
          { libelle: "A", x: 10, y: 10 },
          { libelle: "B", x: 50, y: 90 },
          { libelle: "C", x: 140, y: 100 },
        ],
        axes: { x: "Réel", y: "Prédit" },
        diagonale: "prédit = observé",
      },
    });

    const trait = page.querySelector("[data-diagonale] line");
    const lu = (nom: string) => Number(trait?.getAttribute(nom));
    const juste = page.querySelector("circle");
    const x = Number(juste?.getAttribute("cx"));
    const attendu = lu("y1") + ((x - lu("x1")) / (lu("x2") - lu("x1"))) * (lu("y2") - lu("y1"));
    expect(Number(juste?.getAttribute("cy"))).toBeCloseTo(attendu, 1);
    expect(page.textContent).toContain("prédit = observé");
  });
});

describe("intervalles", () => {
  const donnees = {
    lignes: [
      { categorie: "Âge", valeur: 1.04, bas: 0.98, haut: 1.11 },
      { categorie: "Grade 3", valeur: 1.38, bas: 1.23, haut: 1.55 },
      { categorie: "Grade 2 (référence)", valeur: 1, bas: null, haut: null },
    ],
    repere: { libelle: "sans effet", valeur: 1 },
  };
  const rapport = {
    composition: "intervalles",
    encodage: {
      categorie: "variable",
      valeurs: ["hr"],
      serie: null,
      unites: { hr: null },
      libelles: { hr: "Rapport de risque" },
      bornes: { hr: ["hr_bas", "hr_haut"] },
      decimales: { hr: 2, hr_bas: 2, hr_haut: 2 },
    },
    donnees,
  };

  // Bug attrapé : une barre centrée sur l'estimation au lieu d'aller d'une borne à l'autre ; la
  // ligne « sans effet » placée ailleurs qu'à 1.
  it("va de la borne basse à la borne haute, face au repère", () => {
    const page = dessin(rapport);

    const repere = Number(page.querySelector("[data-repere] line")?.getAttribute("x1"));
    const etendue = (i: number) => {
      const d = page.querySelectorAll("[data-intervalle]")[i]?.getAttribute("d") ?? "";
      const [, bas, haut] = /^M(-?[\d.]+),-?[\d.]+H(-?[\d.]+)/.exec(d) ?? [];
      return [Number(bas), Number(haut)] as const;
    };
    expect(etendue(0)[0]).toBeLessThan(repere);
    expect(etendue(0)[1]).toBeGreaterThan(repere);
    expect(etendue(1)[0]).toBeGreaterThan(repere);
    expect(page.textContent).toContain("1,38 [1,23 ; 1,55]");
    expect(page.textContent).toContain("Rapport de risque");
  });

  // Bug attrapé : une modalité de référence, sans bornes, fait échouer le dessin ou reçoit une barre.
  it("dessine une estimation sans bornes comme un point seul", () => {
    const page = dessin(rapport);

    expect(page.querySelectorAll("[data-ligne]")).toHaveLength(3);
    expect(page.querySelectorAll("[data-intervalle]")).toHaveLength(2);
    expect(page.querySelectorAll("[data-ligne] circle")).toHaveLength(3);
  });

  const avec = (lignes: object[], decimales: Record<string, number>) => ({
    ...rapport,
    encodage: { ...rapport.encodage, decimales },
    donnees: { lignes, repere: null },
  });

  // Bug attrapé : « 0 [0 ; 0,9] » : les décimales de la borne haute imposées à une estimation minuscule.
  it("n'écrit jamais zéro pour une petite valeur", () => {
    const petites = [{ categorie: "a", valeur: 0.00012, bas: 0.00005, haut: 0.9 }];
    const page = dessin(avec(petites, { hr_haut: 2 }));

    expect(page.textContent).toContain("0,00012 [0,00005 ; 0,9]");
  });

  // Bug attrapé : trois nombres de dix chiffres prennent toute la largeur : la barre fait un pixel.
  it("abrège les grandes valeurs", () => {
    const grandes = [{ categorie: "a", valeur: 12345678, bas: 9345678, haut: 23456789 }];
    const page = dessin(avec(grandes, { hr: 1, hr_bas: 1, hr_haut: 1 }));

    expect(page.textContent).toMatch(/12,3\sM \[9,3\sM ; 23,5\sM\]/);
  });

  // Bug attrapé : deux intervalles d'une comparaison, chacun sur son axe : on compare des longueurs
  // qui n'ont pas la même échelle.
  it("suit l'échelle commune d'une comparaison", () => {
    const largeurBarre = (echelle: Echelle | null) => {
      const d =
        dessin(rapport, echelle).querySelector("[data-intervalle]")?.getAttribute("d") ?? "";
      const [, bas, haut] = /^M(-?[\d.]+),-?[\d.]+H(-?[\d.]+)/.exec(d) ?? [];
      return Number(haut) - Number(bas);
    };

    expect(largeurBarre({ min: 0, max: 10 })).toBeLessThan(largeurBarre(null) / 3);
  });

  // Bug attrapé : `intervalles` inconnu de l'export, qui retombe sur des barres sans données.
  it("s'écrit aussi dans la page exportée", async () => {
    const texte = await texteExporte(rapport);

    expect(texte).toContain("1,38 [1,23 ; 1,55]");
    expect(texte).toContain("sans effet (1)");
  });

  // Bug attrapé : la hauteur d'un graphique ordinaire pour vingt lignes : les libellés se chevauchent.
  it("s'allonge avec le nombre de lignes", () => {
    expect(hauteurLogique("intervalles", 2)).toBeLessThan(hauteurLogique("intervalles", 6));
    expect(hauteurLogique("intervalles", 20)).toBeGreaterThanOrEqual(20 * 24);
  });
});
