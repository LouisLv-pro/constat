// @vitest-environment jsdom
import type { AssembledToolCall } from "@langchain/react";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { EtapesTour } from "./EtapesTour";

// Spec 67, « À ne pas animer » : les repliables du fil (étapes d'un tour, repliées en fin de tour)
// s'ouvrent sans animation de hauteur ; le fil rattrape son défilement à ce moment (specs 09, 63).
// Les repliables hors du fil, eux, gagnent une animation de hauteur : si elle est posée dans
// `components/ui/collapsible.tsx`, le fil en hérite. Le test rend donc `EtapesTour` (et les `Etape`
// qu'il contient), ouvre chaque repliable et lit les classes rendues, pas les sources.

/** Classes ou styles qui animent une hauteur (keyframes Radix, transition de hauteur, grille). */
const HAUTEUR =
  /animate-(collapsible|accordion)|transition-\[[^\]]*(height|grid-template-rows)|--radix-collapsible-content-height|interpolate-size/;

function appel(id: string, sql: string): AssembledToolCall {
  return {
    name: "interroger",
    callId: id,
    id,
    namespace: [],
    input: { sql, id: `analyse-${id}` },
    args: { sql, id: `analyse-${id}` },
    output: { lignes: [{ ville: "Lyon", ca: 12 }] },
    status: "finished",
    error: undefined,
  };
}

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  vi.stubGlobal("fetch", () => new Promise(() => {}));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** Ouvre tous les repliables fermés, y compris ceux qui apparaissent après une ouverture. */
function toutOuvrir() {
  for (let tour = 0; tour < 5; tour++) {
    const fermes = screen
      .queryAllByRole("button")
      .filter((b) => b.getAttribute("aria-expanded") === "false");
    if (fermes.length === 0) return;
    for (const bouton of fermes) act(() => fireEvent.click(bouton));
  }
}

/** Le contenu de chaque repliable et son parent (une grille qui anime ses rangées, par exemple). */
function animationsDeHauteur(): string[] {
  const contenus = document.querySelectorAll<HTMLElement>("[data-slot='collapsible-content']");
  return [...contenus].flatMap((contenu) =>
    [contenu, contenu.parentElement].flatMap((e) => {
      if (!e) return [];
      const trace = `${e.getAttribute("class") ?? ""} ${e.getAttribute("style") ?? ""}`;
      return HAUTEUR.test(trace) ? [trace.trim()] : [];
    }),
  );
}

describe("repliables du fil", () => {
  // Bug attrapé : l'animation de hauteur ajoutée aux repliables de la barre et des preuves passe
  // par le composant partagé ; le résumé des étapes s'ouvre en glissant et le fil saute pendant
  // qu'il rattrape son défilement.
  it("n'animent pas la hauteur à l'ouverture du résumé des étapes et des étapes", () => {
    render(
      <EtapesTour
        appels={[appel("a", "SELECT 1"), appel("b", "SELECT 2")]}
        tourFini
        affichage="resumer"
        memoireEnAttente={false}
      />,
    );

    toutOuvrir();

    expect(document.querySelectorAll("[data-slot='collapsible-content']").length).toBeGreaterThan(
      0,
    );
    expect(animationsDeHauteur()).toEqual([]);
  });
});
