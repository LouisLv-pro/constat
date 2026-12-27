// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { Diapositive } from "./composants/Diapositive";
import { variablesDeMarque } from "./theme";
import type { Diapositive as TypeDiapositive, Support } from "./types";

// Spec 88 : couverture sur le fond de la marque, logo de 40 px (`h-10`) posé sans pastille, sauf
// si `diapositive.pastille` vaut `true` (élément `data-pastille`) ; la période des données à la
// place du nombre de diapositives ; logo de 20 px (`h-5`) dans le pied des diapositives de
// contenu. Rendu par le répartiteur public `Diapositive`.

const LOGO = `data:image/svg+xml;base64,${btoa(
  '<svg xmlns="http://www.w3.org/2000/svg" width="240" height="80"><rect width="240" height="80" fill="#155D4B"/></svg>',
)}`;

const PERIODE = "janvier 2023 à décembre 2025";

function support(couverture: Record<string, unknown>, titre = "Bilan Orvane"): Support {
  return {
    format: 1,
    titre,
    sous_titre: null,
    marque: {
      nom: "Orvane",
      sombre: false,
      couleurs: { primary: "#155D4B", accent: "#C98A1B", text: "#1B1F1D", background: "#FFFDF8" },
      polices: { heading: "Fraunces", body: "Inter" },
      series: ["#155D4B", "#C5871A", "#2F74D0", "#D0561B", "#C7457C"],
      logo: null,
    },
    diapositives: [
      { gabarit: "couverture", chemin: "couverture", ...couverture },
      { gabarit: "conclusion", chemin: "conclusion", actions: ["Ouvrir deux boutiques."] },
    ],
  } as unknown as Support;
}

function dessiner(s: Support, indice: number) {
  const diapositive = s.diapositives[indice] as TypeDiapositive;
  return render(
    <Diapositive
      diapositive={diapositive}
      contexte={{ support: s, logo: LOGO, numero: indice + 1, total: 7, section: null }}
      variables={variablesDeMarque(s.marque)}
    />,
  );
}

function logo(conteneur: HTMLElement): HTMLImageElement {
  const img = conteneur.querySelector<HTMLImageElement>(`img[src="${LOGO}"]`);
  if (img === null) throw new Error("logo absent");
  return img;
}

/** Un ancêtre arrondi du logo, sous le cadre de la diapositive : la pastille blanche d'avant. */
function ancetreArrondi(img: HTMLElement): HTMLElement | null {
  let noeud = img.parentElement;
  while (noeud !== null && !noeud.hasAttribute("data-diapo")) {
    if ([...noeud.classList].some((c) => c.startsWith("rounded"))) return noeud;
    noeud = noeud.parentElement;
  }
  return null;
}

afterEach(() => {
  cleanup();
});

describe("couverture", () => {
  // Critère : le logo de la couverture n'a pas de pastille quand son contraste sur le fond
  // atteint 3:1 (Python écrit alors `pastille: false`). Bug attrapé : pastille blanche gardée
  // en dur sous tout logo.
  it("pose le logo sans pastille quand pastille vaut false", () => {
    const { container } = dessiner(support({ pastille: false, periode: PERIODE }), 0);

    expect(container.querySelector("[data-pastille]")).toBeNull();
    expect(ancetreArrondi(logo(container))).toBeNull();
  });

  // Bug attrapé : une version publiée avant la spec 88 (sans la clé) dessinée avec pastille.
  it("pose le logo sans pastille quand la clé pastille est absente", () => {
    const { container } = dessiner(support({}), 0);

    expect(container.querySelector("[data-pastille]")).toBeNull();
    expect(ancetreArrondi(logo(container))).toBeNull();
  });

  // Bug attrapé : un logo clair sur fond clair posé sans pastille, donc invisible.
  it("met le logo dans une pastille quand pastille vaut true", () => {
    const { container } = dessiner(support({ pastille: true }), 0);

    const pastille = container.querySelector("[data-pastille]");
    expect(pastille).not.toBeNull();
    expect(pastille?.contains(logo(container))).toBe(true);
  });

  // Bug attrapé : logo resté à 32 px (`max-h-8`) au lieu de 40 px.
  it("dessine le logo à 40 px de haut", () => {
    const { container } = dessiner(support({ pastille: false }), 0);

    expect(logo(container).classList.contains("h-10")).toBe(true);
  });

  // Critère : la couverture affiche la période des données au lieu du nombre de diapositives.
  it("affiche la période et plus le nombre de diapositives", () => {
    const { container } = dessiner(support({ periode: PERIODE }), 0);

    expect(container.textContent).toContain(PERIODE);
    expect(container.textContent).not.toMatch(/\d+\s+diapositives/);
  });

  // Bug attrapé : « 7 diapositives » remis faute de période, ou « null » / « undefined » écrit.
  it("n'affiche ni période ni nombre de diapositives sans période", () => {
    for (const couverture of [{}, { periode: null }]) {
      const { container, unmount } = dessiner(support(couverture, "Rapport annuel"), 0);
      const texte = container.textContent ?? "";
      expect(texte).not.toMatch(/diapositives/);
      expect(texte).not.toMatch(/null|undefined/);
      expect(texte).toContain("Orvane");
      unmount();
    }
  });
});

describe("pied des diapositives de contenu", () => {
  // Bug attrapé : logo resté à 16 px (`h-4`).
  it("dessine le logo à 20 px", () => {
    const { container } = dessiner(support({}), 1);

    expect(logo(container).classList.contains("h-5")).toBe(true);
  });

  // Bug attrapé : logo déplacé après le titre du support, ou sorti du pied.
  it("place le logo à gauche du titre du support, dans le pied", () => {
    const { container } = dessiner(support({}), 1);

    const img = logo(container);
    const pied = img.closest("footer");
    expect(pied).not.toBeNull();
    const titre = [...(pied?.querySelectorAll("*") ?? [])].find(
      (e) => e.children.length === 0 && e.textContent === "Bilan Orvane",
    );
    expect(titre).toBeDefined();
    if (titre) {
      expect(img.compareDocumentPosition(titre) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    }
  });
});
