// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BoutonCopierCsv } from "./TableauAnalyse";

// Spec 67 : le bouton de copie garde la largeur de son libellé le plus long, avant, pendant et
// après « Copié ».
//
// jsdom ne mesure rien (toute largeur vaut 0) : le test vérifie le moyen, pas la mesure. Les deux
// libellés restent dans le bouton à chaque instant, superposés dans la même cellule d'une grille ;
// celui qui n'est pas affiché est masqué sans quitter la mise en page (`invisible` ou `opacity-0`,
// pas `hidden` ni `sr-only`) et retiré de l'arbre d'accessibilité (`aria-hidden`). La place du plus
// long est ainsi toujours réservée. Une largeur minimale codée en dur passerait à côté du test,
// et c'est voulu : elle casse dès qu'un libellé change.
// L'horloge est simulée (retour à « Copier en CSV » après un délai), le presse-papiers aussi.

const LONG = "Copier en CSV";
const COURT = "Copié";

beforeEach(() => {
  vi.useFakeTimers();
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: vi.fn(() => Promise.resolve()) },
  });
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

/** L'élément le plus profond du bouton dont le texte est exactement `libelle`. */
function elementDuLibelle(bouton: HTMLElement, libelle: string): HTMLElement {
  const candidats = [...bouton.querySelectorAll<HTMLElement>("*")].filter(
    (e) => e.textContent?.trim() === libelle,
  );
  const trouve = candidats.at(-1);
  if (!trouve) {
    throw new Error(
      `Aucun élément du bouton ne porte seul « ${libelle} » : « ${bouton.textContent} »`,
    );
  }
  return trouve;
}

function classesJusquAuBouton(element: HTMLElement, bouton: HTMLElement): string[] {
  const classes: string[] = [];
  for (let e: HTMLElement | null = element; e && e !== bouton; e = e.parentElement) {
    classes.push(...(e.getAttribute("class") ?? "").split(/\s+/));
  }
  return classes;
}

/** Vérifie qu'un libellé est affiché et que l'autre réserve sa place sans être annoncé. */
function verifierLibelles(affiche: string, reserve: string) {
  const bouton = screen.getByRole("button", { name: affiche });
  const visible = elementDuLibelle(bouton, affiche);
  const cache = elementDuLibelle(bouton, reserve);

  const classesCache = classesJusquAuBouton(cache, bouton);
  expect(classesCache.some((c) => c === "invisible" || c === "opacity-0")).toBe(true);
  expect(classesCache).not.toContain("hidden");
  expect(classesCache).not.toContain("sr-only");
  expect(cache.closest("[aria-hidden='true']")).not.toBeNull();
  expect(classesJusquAuBouton(visible, bouton)).not.toContain("invisible");

  let commun: HTMLElement | null = visible.parentElement;
  while (commun && !commun.contains(cache)) commun = commun.parentElement;
  expect(commun?.className ?? "").toMatch(/(^|\s)(inline-)?grid(\s|$)/);
}

async function cliquer() {
  fireEvent.click(screen.getByRole("button"));
  await act(async () => {
    await Promise.resolve();
  });
}

describe("bouton « Copier en CSV »", () => {
  // Bug attrapé : seul le libellé courant est rendu, le bouton rétrécit à « Copié » et décale ce
  // qui le suit dans la barre d'actions.
  it("réserve la place du libellé le plus long avant la copie", () => {
    render(<BoutonCopierCsv lignes={[{ ville: "Lyon", ca: 12 }]} />);

    verifierLibelles(LONG, COURT);
  });

  // Bug attrapé : pendant « Copié », le libellé long est retiré (`hidden`) au lieu d'être masqué,
  // ou reste annoncé en même temps que « Copié ».
  it("garde la même place pendant « Copié » et n'annonce que « Copié »", async () => {
    render(<BoutonCopierCsv lignes={[{ ville: "Lyon", ca: 12 }]} />);

    await cliquer();

    verifierLibelles(COURT, LONG);
  });

  // Bug attrapé : au retour, l'ancien libellé « Copié » disparaît de la mise en page et le
  // bouton change encore de largeur.
  it("garde la même place après le retour au libellé d'origine", async () => {
    render(<BoutonCopierCsv lignes={[{ ville: "Lyon", ca: 12 }]} />);

    await cliquer();
    act(() => {
      vi.advanceTimersByTime(5000);
    });

    verifierLibelles(LONG, COURT);
  });
});
