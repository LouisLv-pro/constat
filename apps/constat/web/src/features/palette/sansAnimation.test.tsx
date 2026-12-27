// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { createRef, type ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Parametres } from "@/features/parametres/Parametres";
import { AideRaccourcis } from "./AideRaccourcis";
import { BoitePalette } from "./BoitePalette";
import type { EntreePalette } from "./palette";

// Spec 67, « À retirer » : la palette de commandes, l'aide des raccourcis et les Paramètres ouverts
// par raccourci s'ouvrent et se ferment sans animation : ni la boîte, ni le voile, ni les lignes.
// Les Paramètres ouverts au clic gardent l'animation de modale (témoin : sans lui, retirer toute
// animation de `DialogContent` ferait passer ces tests).
//
// API supposée (la spec dit seulement « une option pour s'ouvrir sans animation ») :
// `Parametres` reçoit `parRaccourci?: boolean`, vrai quand ⌘, l'a ouverte. Passée sans typage
// tant qu'elle n'existe pas, pour que le reste de la suite compile.

// Dernier segment d'une classe Tailwind, quelles que soient ses variantes (`data-[state=open]:…`).
const ANIMATION = /(?:^|:)(?:animate-(?!none\b)|fade-(?:in|out)|zoom-(?:in|out)|slide-(?:in|out))/;

describe("détection des classes d'animation", () => {
  // Garde du test lui-même : une variante à crochets ne doit pas cacher une animation.
  it("reconnaît les variantes à crochets et ignore `animate-none`", () => {
    expect(ANIMATION.test("data-[state=open]:animate-in")).toBe(true);
    expect(ANIMATION.test("data-open:fade-in-0")).toBe(true);
    expect(ANIMATION.test("motion-reduce:data-open:animate-none")).toBe(false);
  });
});

/** Classes d'animation d'entrée ou de sortie portées par l'élément. */
function animations(element: Element): string[] {
  return (element.getAttribute("class") ?? "").split(/\s+/).filter((c) => ANIMATION.test(c));
}

/** La boîte, son voile et toutes les lignes de sa liste, avec leurs classes d'animation. */
function animationsDeLaSurface(): Record<string, string[]> {
  const boite = screen.getByRole("dialog");
  const elements = [
    boite,
    ...document.querySelectorAll("[data-slot$='overlay']"),
    ...boite.querySelectorAll("[role='option'], li"),
  ];
  return Object.fromEntries(
    elements
      .map((e, i): [string, string[]] => [
        `${i}:${e.getAttribute("data-slot") ?? e.tagName}`,
        animations(e),
      ])
      .filter(([, a]) => a.length > 0),
  );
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
  vi.stubGlobal(
    "matchMedia",
    (requete: string) =>
      ({
        matches: false,
        media: requete,
        addEventListener() {},
        removeEventListener() {},
        addListener() {},
        removeListener() {},
      }) as unknown as MediaQueryList,
  );
  // Réseau coupé : les rubriques des Paramètres restent en chargement.
  vi.stubGlobal("fetch", () => new Promise(() => {}));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const entree = (id: string, libelle: string): EntreePalette => ({
  id,
  libelle,
  groupe: "Commandes",
  categorie: "commande",
  motsCles: [],
  raccourci: null,
  lancer: () => {},
});

const ParametresLibres = Parametres as unknown as ComponentType<Record<string, unknown>>;

function rendreParametres(options: Record<string, unknown>) {
  render(
    <ParametresLibres
      open
      onOpenChange={() => {}}
      projet={null}
      onChange={async () => {}}
      retourFocus={createRef<HTMLElement>()}
      {...options}
    />,
  );
}

describe("surfaces ouvertes au clavier, sans animation", () => {
  // Bug attrapé : la palette, ouverte cent fois par jour à ⌘K, garde le zoom et le fondu de la
  // modale shadcn, ou ses lignes reçoivent une entrée échelonnée.
  it("la palette de commandes n'a aucune animation d'entrée ni de sortie", () => {
    render(
      <BoitePalette
        open
        requete=""
        indexActif={0}
        entrees={[entree("a", "Nouvelle conversation"), entree("b", "Ouvrir les Paramètres")]}
        recents={[]}
        mac
        onSaisir={() => {}}
        onDeplacer={() => {}}
        onChoisirIndex={() => {}}
        onValider={() => {}}
        onFermer={() => {}}
      />,
    );

    expect(screen.getAllByRole("option").length).toBeGreaterThan(0);
    expect(animationsDeLaSurface()).toEqual({});
  });

  // Bug attrapé : l'aide ouverte par `?` hérite de l'animation de `DialogContent`.
  it("l'aide des raccourcis n'a aucune animation d'entrée ni de sortie", () => {
    render(<AideRaccourcis open onOpenChange={() => {}} retourFocus={null} />);

    expect(animationsDeLaSurface()).toEqual({});
  });

  // Bug attrapé : l'option est posée sur la palette et l'aide mais pas transmise par les
  // Paramètres, ouverts au clavier par ⌘, avec l'animation de modale.
  it("les Paramètres ouverts par raccourci n'ont aucune animation d'entrée ni de sortie", () => {
    rendreParametres({ parRaccourci: true });

    expect(animationsDeLaSurface()).toEqual({});
  });

  // Témoin. Bug attrapé : l'animation est retirée de toutes les modales, y compris celles qui
  // s'ouvrent au clic et doivent garder leur entrée de 200 ms.
  it("les Paramètres ouverts au clic gardent leur animation d'entrée", () => {
    rendreParametres({ parRaccourci: false });

    expect(animations(screen.getByRole("dialog"))).not.toEqual([]);
  });
});
