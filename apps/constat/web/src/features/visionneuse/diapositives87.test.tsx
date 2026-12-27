// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { URL as UrlNode } from "node:url";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { Diapositive } from "./composants/Diapositive";
import { construirePageExport } from "./export";
import { formaterNombre } from "./format";
import { SUPPORT_DEMO } from "./galerie/donnees";
import { HAUTEUR_DIAPO } from "./miseEnPage";
import { variablesDeMarque } from "./theme";
import type { Diapositive as TypeDiapositive, Support } from "./types";

// Spec 87 : des diapositives à l'échelle d'une projection, la part dessinée par le web. Rendu par
// le répartiteur public `Diapositive` (statique, comme la pellicule et l'export, sauf mention) et
// par `construirePageExport`.
//
// Tailwind n'est pas chargé sous vitest : ces tests injectent une feuille `.text-<jeton>{font-size}`
// tirée des `--text-*` de `apps/_shared/theme.css` (généré par `pnpm tokens`), et lisent couleurs
// et tailles par les classes de DESIGN.md (`text-<jeton>`, `text-<couleur>`, `fill-<couleur>`,
// `bg-<couleur>`), les styles en ligne et les attributs SVG.
//
// Formes que la spec ne fixe pas et que ces tests fixent :
// - l'en-tête d'une diapositive de contenu est un `<header>` dont la hauteur est un style en ligne
//   (comme aujourd'hui `GEOMETRIE.entete`) ; la présence d'un sous-titre vient de `sous_titre` ;
// - la zone du graphique est le plus haut ancêtre du `<svg>` du graphique, sous la diapositive,
//   qui porte une hauteur en ligne ;
// - une valeur écrite est un `<text>` SVG du graphique dont le texte vaut `formaterNombre(valeur)` ;
// - l'encadré au format compact porte `format: "compact"` (contrat de test_spec_87.py).

const D0 = "sections[0].diapositives[0]";
const INSECABLE = String.fromCharCode(0xa0);

const THEME = readFileSync(
  new UrlNode("../../../../../_shared/theme.css", import.meta.url),
  "utf8",
);

/** Taille en px de chaque jeton de texte (`--text-<nom>: <n>px`), sans les sous-propriétés. */
const TAILLES = new Map(
  [...THEME.matchAll(/--text-([a-z0-9-]+):\s*([\d.]+)px;/g)]
    .filter((m) => !(m[1] ?? "").includes("--"))
    .map((m) => [m[1] ?? "", Number(m[2])]),
);
/** Noms des jetons de couleur (`--color-<nom>`). */
const COULEURS = new Set([...THEME.matchAll(/--color-([a-z0-9-]+):/g)].map((m) => m[1] ?? ""));

let feuille: HTMLStyleElement | null = null;

beforeAll(() => {
  feuille = document.createElement("style");
  feuille.textContent = [...TAILLES]
    .map(([nom, taille]) => `.text-${nom}{font-size:${taille}px}`)
    .join("\n");
  document.head.append(feuille);
});

afterAll(() => {
  feuille?.remove();
});

afterEach(() => {
  cleanup();
});

// --- Supports ------------------------------------------------------------------------------------

function supportDe(diapositive: Record<string, unknown>, titre = "Bilan des ventes"): Support {
  return {
    format: 2,
    titre,
    sous_titre: null,
    marque: null,
    diapositives: [{ gabarit: "couverture", chemin: "couverture" }, diapositive],
  } as unknown as Support;
}

function preuve(champs: Record<string, unknown>): Record<string, unknown> {
  return {
    gabarit: "preuve",
    chemin: D0,
    titre: "Lyon porte la croissance du réseau",
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe: false,
    polarite: "HIGHER_IS_BETTER",
    mesure: null,
    disposition: "graphique",
    graphiques: [],
    ...champs,
  };
}

function barres(miseEnAvant: string | null = "Lyon"): Record<string, unknown> {
  return {
    chemin: `${D0}.graphiques[0]`,
    analyse: "ca-par-ville",
    composition: "barres",
    candidates: ["barres", "tableau"],
    choisie_par: "regle",
    encodage: { categorie: "ville", valeurs: ["ca"], serie: null, unites: { ca: null } },
    mise_en_avant: miseEnAvant,
    donnees: {
      categories: ["Paris", "Lyon", "Lille"],
      series: [{ nom: "CA", valeurs: [413, 527, 241] }],
    },
  };
}

/** Valeurs distinctes, aucune ronde (jamais égale à une graduation de l'axe). */
function valeursDistinctes(nombre: number): number[] {
  return Array.from({ length: nombre }, (_, i) => {
    const v = 113 + 29 * i;
    return v % 50 === 0 ? v + 1 : v;
  });
}

/** `barres_groupees` de deux séries : `nombreBarres` barres en tout (pair). */
function groupees(nombreBarres: number): { graphique: Record<string, unknown>; valeurs: number[] } {
  const valeurs = valeursDistinctes(nombreBarres);
  const categories = Array.from({ length: nombreBarres / 2 }, (_, i) => `Zone ${i + 1}`);
  return {
    valeurs,
    graphique: {
      chemin: `${D0}.graphiques[0]`,
      analyse: "ca-zone-annee",
      composition: "barres_groupees",
      candidates: ["barres_groupees", "tableau"],
      choisie_par: "regle",
      encodage: {
        categorie: "zone",
        valeurs: ["ca_2024", "ca_2025"],
        serie: null,
        unites: { ca_2024: null, ca_2025: null },
      },
      mise_en_avant: null,
      donnees: {
        categories,
        series: [
          { nom: "CA 2024", valeurs: valeurs.slice(0, categories.length) },
          { nom: "CA 2025", valeurs: valeurs.slice(categories.length) },
        ],
      },
    },
  };
}

// --- Montage et lecture du DOM -------------------------------------------------------------------

async function monter(support: Support, indice: number, statique = true): Promise<HTMLElement> {
  const diapositive = support.diapositives[indice] as TypeDiapositive;
  const { container } = render(
    <Diapositive
      diapositive={diapositive}
      contexte={{
        support,
        logo: null,
        numero: indice + 1,
        total: support.diapositives.length,
        section: null,
      }}
      variables={variablesDeMarque(support.marque)}
      statique={statique}
    />,
  );
  // Recharts dessine ses axes et ses barres aux rendus suivants.
  await new Promise((resolve) => setTimeout(resolve, 60));
  const diapo = container.querySelector<HTMLElement>("[data-diapo]");
  if (diapo === null) throw new Error("diapositive absente");
  return diapo;
}

function px(valeur: string | null | undefined): number | null {
  const m = /^\s*([\d.]+)px\s*$/.exec(valeur ?? "");
  return m ? Number(m[1]) : null;
}

/** Texte propre d'un élément : ses nœuds de texte directs (les `<title>` SVG sont à part). */
function textePropre(element: Element): string {
  return [...element.childNodes]
    .filter((n) => n.nodeType === Node.TEXT_NODE)
    .map((n) => n.textContent ?? "")
    .join("")
    .trim();
}

/** Sans aucune espace (`\s` couvre l'insécable et l'espace fine des nombres en français). */
function sansEspaces(texte: string): string {
  return texte.replace(/\s/g, "");
}

function ancetres(element: Element, racine: Element): Element[] {
  const chaine: Element[] = [];
  let noeud: Element | null = element;
  while (noeud !== null) {
    chaine.push(noeud);
    if (noeud === racine) break;
    noeud = noeud.parentElement;
  }
  return chaine;
}

/** Nom du jeton d'une valeur `var(--color-<nom>)`, sinon `null`. */
function jetonCouleur(valeur: string | null | undefined): string | null {
  return /var\(--color-([a-z0-9-]+)\)/.exec(valeur ?? "")?.[1] ?? null;
}

/** Jeton de couleur effectif du texte d'un élément (lui ou son plus proche ancêtre qui en pose). */
function couleurEffective(element: Element, racine: Element): string | null {
  for (const e of ancetres(element, racine)) {
    const style = (e as HTMLElement).style;
    const enLigne = jetonCouleur(style?.getPropertyValue("fill")) ?? jetonCouleur(style?.color);
    if (enLigne) return enLigne;
    const attribut = jetonCouleur(e.getAttribute("fill"));
    if (attribut) return attribut;
    for (const classe of e.classList) {
      const m = /^(?:text|fill)-([a-z0-9-]+)$/.exec(classe);
      if (m && COULEURS.has(m[1] ?? "")) return m[1] ?? null;
    }
  }
  return null;
}

/** Taille effective du texte d'un élément, en px (16 par défaut, celle du navigateur). */
function tailleEffective(element: Element, racine: Element): number {
  for (const e of ancetres(element, racine)) {
    const enLigne = px((e as HTMLElement).style?.fontSize);
    if (enLigne !== null) return enLigne;
    const attribut = px(e.getAttribute("font-size")) ?? Number(e.getAttribute("font-size") ?? NaN);
    if (Number.isFinite(attribut)) return attribut;
    for (const classe of e.classList) {
      const taille = TAILLES.get(classe.replace(/^text-/, ""));
      if (classe.startsWith("text-") && taille !== undefined) return taille;
    }
  }
  return 16;
}

/** Éléments qui portent un texte visible (les `<title>` SVG sont des infobulles). */
function elementsTextes(racine: Element): Element[] {
  return [racine, ...racine.querySelectorAll("*")].filter(
    (e) => e.localName !== "title" && textePropre(e) !== "",
  );
}

function elementDuTexte(racine: Element, texte: string): Element {
  const trouve = elementsTextes(racine).find((e) => textePropre(e) === texte);
  if (!trouve) throw new Error(`texte absent : ${texte}`);
  return trouve;
}

/** Texte entier d'un `<text>` SVG (`<tspan>` compris), sans son `<title>`. */
function texteSvg(element: Element): string {
  return [...element.childNodes]
    .filter((n) => n.nodeName !== "title")
    .map((n) => n.textContent ?? "")
    .join("");
}

/** Valeurs de `valeurs` écrites dans un `<text>` du graphique, une entrée par texte trouvé. */
function valeursEcrites(racine: Element, valeurs: number[]): number[] {
  const attendus = new Map(valeurs.map((v) => [sansEspaces(formaterNombre(v)), v]));
  return [...racine.querySelectorAll("svg text")]
    .map((t) => attendus.get(sansEspaces(texteSvg(t))))
    .filter((v): v is number => v !== undefined);
}

/** Couleur concrète d'une valeur CSS (`var(--x)` résolue par les variables du support). */
function resoudre(valeur: string | null | undefined, variables: Record<string, string>): string {
  let courante = (valeur ?? "").trim();
  for (let i = 0; i < 5; i++) {
    const nom = /^var\((--[a-z0-9-]+)\)$/.exec(courante)?.[1];
    if (!nom) break;
    courante = (variables[nom] ?? "").trim();
  }
  return courante.toLowerCase();
}

/** Couleur de fond d'une puce : classe `bg-<couleur>` ou fond en ligne. */
function fondDe(element: HTMLElement, variables: Record<string, string>): string {
  for (const classe of element.classList) {
    const m = /^bg-([a-z0-9-]+)$/.exec(classe);
    if (m) return resoudre(`var(--color-${m[1]})`, variables);
  }
  return resoudre(element.style.backgroundColor || element.style.background, variables);
}

// --- En-tête et zone du graphique ----------------------------------------------------------------

function hauteurEntete(diapo: HTMLElement): number | null {
  return px(diapo.querySelector<HTMLElement>("header")?.style.height);
}

function hauteurZoneGraphique(diapo: HTMLElement): number {
  const svg = diapo.querySelector("svg.recharts-surface");
  if (svg === null) throw new Error("graphique absent");
  const hauteurs = ancetres(svg, diapo)
    .filter((e) => e !== diapo)
    .map((e) => px((e as HTMLElement).style?.height))
    .filter((h): h is number => h !== null && h < HAUTEUR_DIAPO);
  return Math.max(0, ...hauteurs);
}

describe("en-tête et zone du graphique (spec 87)", () => {
  // Bug attrapé : en-tête figé à 140 px quelle que soit la diapositive (le graphique n'occupe
  // qu'environ 36 % de la toile), ou corps qui ne récupère pas la place rendue par l'en-tête.
  it("sans sous-titre : en-tête de 96 px, zone du graphique d'au moins 396 px", async () => {
    const diapo = await monter(supportDe(preuve({ graphiques: [barres()] })), 1);

    expect(hauteurEntete(diapo)).toBe(96);
    expect(hauteurZoneGraphique(diapo)).toBeGreaterThanOrEqual(396);
  });

  // Bug attrapé : sous-titre coupé ou chevauchant le graphique dans un en-tête de 96 px, ou
  // hauteur tirée d'autre chose que la présence du sous-titre.
  it("avec sous-titre : en-tête de 128 px", async () => {
    const diapo = await monter(
      supportDe(preuve({ sous_titre: "Troisième trimestre 2026", graphiques: [barres()] })),
      1,
    );

    expect(hauteurEntete(diapo)).toBe(128);
  });
});

// --- Valeurs écrites sur les colonnes ------------------------------------------------------------

describe("valeurs écrites sur les colonnes groupées (spec 87)", () => {
  // Bug attrapé : colonnes groupées sans étiquette (capture 07), ou une seule série étiquetée.
  it("8 barres portent 8 valeurs écrites, une par barre", async () => {
    const { graphique, valeurs } = groupees(8);
    const diapo = await monter(supportDe(preuve({ graphiques: [graphique] })), 1);

    expect(valeursEcrites(diapo, valeurs).sort((a, b) => a - b)).toEqual(valeurs);
  });

  // Bug attrapé : seuil appliqué par catégorie (12) ou en comparaison stricte (« moins de 24 »).
  it("24 barres portent encore 24 valeurs écrites", async () => {
    const { graphique, valeurs } = groupees(24);
    const diapo = await monter(supportDe(preuve({ graphiques: [graphique] })), 1);

    expect(valeursEcrites(diapo, valeurs).sort((a, b) => a - b)).toEqual(valeurs);
  });

  // Bug attrapé : étiquettes illisibles qui se chevauchent sur un graphique dense.
  it("au-delà de 24 barres, aucune valeur écrite", async () => {
    const { graphique, valeurs } = groupees(26);
    const diapo = await monter(supportDe(preuve({ graphiques: [graphique] })), 1);

    expect(diapo.querySelector("svg.recharts-surface")).not.toBeNull();
    expect(valeursEcrites(diapo, valeurs)).toEqual([]);
  });
});

// --- Une seule couleur d'accent ------------------------------------------------------------------

describe("une seule couleur d'accent sans marque (spec 87)", () => {
  // Bug attrapé : deux bleus sur la même diapositive, `link` (#0070f3) pour la puce et
  // `series-1` (#2f74d0) pour la barre mise en avant (capture 07).
  it("la puce « Point clé » et la barre mise en avant ont la même couleur", async () => {
    const support = supportDe(preuve({ cle: true, graphiques: [barres("Lyon")] }));
    const variables = variablesDeMarque(null);
    const diapo = await monter(support, 1);

    const puce = [...diapo.querySelectorAll<HTMLElement>("[aria-hidden]")].find(
      (e) => e.textContent === "" && (e.parentElement?.textContent ?? "").includes("Point clé"),
    );
    expect(puce, "puce du repère « Point clé »").toBeDefined();
    const attenuee = resoudre("var(--color-series-muted)", variables);
    const enAvant = [
      ...new Set(
        [...diapo.querySelectorAll(".recharts-rectangle")]
          .map((barre) => resoudre(barre.getAttribute("fill"), variables))
          .filter((couleur) => couleur !== "" && couleur !== attenuee),
      ),
    ];

    expect(enAvant).toHaveLength(1);
    expect(fondDe(puce as HTMLElement, variables)).toBe(enAvant[0]);
  });
});

// --- Pas de mute sous 18 px ----------------------------------------------------------------------

describe("textes de diapositive sous 18 px (spec 87)", () => {
  // Bug attrapé : graduations, catégories, pied ou libellés d'encadré en `mute` (environ 3,5:1
  // sur blanc), illisibles projetés. Corpus : toutes les diapositives de la galerie.
  it("aucun texte de diapositive sous 18 px n'utilise mute", async () => {
    const fautes: string[] = [];
    let petits = 0;
    let petitsSvg = 0;
    for (let i = 0; i < SUPPORT_DEMO.diapositives.length; i++) {
      const diapo = await monter(SUPPORT_DEMO, i);
      const nom = `${SUPPORT_DEMO.diapositives[i]?.gabarit} ${SUPPORT_DEMO.diapositives[i]?.chemin}`;
      for (const element of elementsTextes(diapo)) {
        const taille = tailleEffective(element, diapo);
        if (taille >= 18) continue;
        petits += 1;
        if (element.closest("svg")) petitsSvg += 1;
        if (couleurEffective(element, diapo) === "mute")
          fautes.push(`${nom} : « ${textePropre(element)} » (${taille} px)`);
      }
      cleanup();
    }

    // Le balayage voit bien les petits textes, graduations SVG comprises.
    expect(petits).toBeGreaterThan(20);
    expect(petitsSvg).toBeGreaterThan(0);
    expect(fautes).toEqual([]);
  }, 60_000);
});

// --- Export : mêmes tailles que la visionneuse ---------------------------------------------------

/** Règles `.eN{…}` de la feuille de la page exportée, par classe. */
function reglesExport(html: string): Map<string, Map<string, string>> {
  const regles = new Map<string, Map<string, string>>();
  for (const m of html.matchAll(/\.(e[0-9a-z]+)\{([^}]*)\}/g)) {
    const declarations = new Map<string, string>();
    for (const d of (m[2] ?? "").split(";")) {
      const [propriete, ...valeur] = d.split(":");
      if (propriete) declarations.set(propriete.trim(), valeur.join(":").trim());
    }
    regles.set(m[1] ?? "", declarations);
  }
  return regles;
}

/** Taille effective d'un élément de la page exportée (classe `eN`, attribut, ancêtres). */
function tailleExportee(element: Element, regles: Map<string, Map<string, string>>): number | null {
  let noeud: Element | null = element;
  while (noeud !== null) {
    for (const classe of noeud.classList) {
      const taille = px(regles.get(classe)?.get("font-size"));
      if (taille !== null) return taille;
    }
    const attribut = Number(noeud.getAttribute("font-size") ?? NaN);
    if (Number.isFinite(attribut)) return attribut;
    noeud = noeud.parentElement;
  }
  return null;
}

describe("export HTML d'une diapositive (spec 87)", () => {
  // Bug attrapé : l'export garde l'échelle de l'app (titre 32 px, pied 12 px, graduations 12 px)
  // ou une autre que la visionneuse : le PDF projeté ne ressemble pas à l'écran.
  it("porte les tailles de la visionneuse, celles de l'échelle de diapositive", async () => {
    const support = supportDe(
      preuve({
        titre: "Lyon porte la croissance du réseau",
        sous_titre: "Troisième trimestre 2026",
        commentaire: "Lyon tire le réseau depuis le printemps.",
        disposition: "graphique_commentaire",
        graphiques: [barres("Lyon")],
      }),
      "Bilan des ventes",
    );
    const attendues: [string, number][] = [
      ["Lyon porte la croissance du réseau", 40],
      ["Troisième trimestre 2026", 20],
      ["Lyon tire le réseau depuis le printemps.", 20],
      ["Bilan des ventes", 14],
      ["Paris", 16],
      [formaterNombre(527), 18],
    ];

    const visionneuse = await monter(support, 1, false);
    const tailleVisionneuse = new Map(
      attendues.map(([texte]) => {
        const element = elementsTextes(visionneuse).find((e) => textePropre(e) === texte);
        return [texte, element ? tailleEffective(element, visionneuse) : null];
      }),
    );
    cleanup();
    const html = await construirePageExport(support, null);
    const page = new DOMParser().parseFromString(html, "text/html");
    const regles = reglesExport(html);
    const diapo = page.querySelectorAll("section.page")[1];
    if (!diapo) throw new Error("diapositive exportée absente");

    for (const [texte, taille] of attendues) {
      const exportee = tailleExportee(elementDuTexte(diapo, texte), regles);
      expect(exportee, `export : ${texte}`).toBe(taille);
      const vue = tailleVisionneuse.get(texte);
      if (vue !== null && vue !== undefined) expect(vue, `visionneuse : ${texte}`).toBe(exportee);
    }
    // Le titre, le sous-titre, le commentaire et le pied se lisent toujours dans la visionneuse.
    for (const [texte] of attendues.slice(0, 4)) {
      expect(tailleVisionneuse.get(texte), texte).not.toBeNull();
    }
  }, 30_000);
});

// --- Encadré en notation compacte ----------------------------------------------------------------

describe("encadré d'un grand nombre (spec 87)", () => {
  // Bug attrapé : « 16 904 200 € » en 56 px déborde de sa colonne de synthèse, ou `format` de
  // Python ignoré par le web (qui garderait son propre seuil).
  it("un encadré de 16 904 200 € au format compact s'écrit « 16,9 M € »", async () => {
    const support = supportDe({
      gabarit: "synthese",
      chemin: D0,
      titre: "Le chiffre d'affaires progresse",
      sous_titre: null,
      commentaire: null,
      cle: false,
      annexe: false,
      polarite: "HIGHER_IS_BETTER",
      mesure: null,
      disposition: "rangee",
      graphiques: [],
      points: ["Le réseau progresse"],
      encadres: [
        {
          analyse: "kpi",
          colonne: "ca_2025",
          ligne: 1,
          valeur: 16904200,
          libelle: "CA 2025",
          unite: "€",
          format: "compact",
        },
      ],
    });

    const diapo = await monter(support, 1);

    expect(diapo.textContent).toContain(`16,9${INSECABLE}M${INSECABLE}€`);
    expect(sansEspaces(diapo.textContent ?? "")).not.toContain("16904200");
  });
});
