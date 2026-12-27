// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";

// Spec 89 : un menu par diapositive liste tous les gabarits. Ceux que le moteur juge possibles
// sont actifs ; les autres sont visibles mais grisés, avec la raison en une phrase calculée par
// Python. Le web n'a aucune règle de gabarit : il affiche les possibles et les raisons reçus.
//
// Forme fixée par ces tests (rôles ARIA, pas la bibliothèque) :
// `MenuGabarit({ options, actuel, occupe?, onChoisir })`, `options` étant la liste `gabarits`
// d'`apercu_edition` (`{gabarit, possible, raison?}`) ; le déclencheur est un bouton nommé
// « Gabarit : <libellé de l'actuel> » ; chaque gabarit est un `menuitem` ; un impossible porte
// `aria-disabled="true"` et affiche sa raison telle quelle ; choisir un possible appelle
// `onChoisir(gabarit)`, un impossible n'appelle rien.
// Chargé à l'exécution : tant que le composant manque, chaque test échoue, pas la compilation.

interface OptionGabarit {
  gabarit: string;
  possible: boolean;
  raison?: string;
}

interface PropsMenuGabarit {
  options: OptionGabarit[];
  actuel: string;
  occupe?: boolean;
  onChoisir: (gabarit: string) => void;
}

const CHEMIN = "./MenuGabarit";

async function composant(): Promise<ComponentType<PropsMenuGabarit>> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as {
    MenuGabarit?: ComponentType<PropsMenuGabarit>;
  };
  if (!module.MenuGabarit) throw new Error("MenuGabarit absent");
  return module.MenuGabarit;
}

// Raisons inventées pour le test : si le web les recalculait ou les reformulait, elles ne
// s'afficheraient pas mot pour mot.
const RAISON_COMPARAISON = "comparaison : il faut deux analyses de même unité (raison du test 7).";
const RAISON_RECOMMANDATION = "recommandation : aucune action dans le contenu (raison du test 9).";

const OPTIONS: OptionGabarit[] = [
  { gabarit: "synthese", possible: true },
  { gabarit: "chiffre_heros", possible: true },
  { gabarit: "preuve", possible: true },
  { gabarit: "comparaison", possible: false, raison: RAISON_COMPARAISON },
  { gabarit: "recommandation", possible: false, raison: RAISON_RECOMMANDATION },
];

async function rendre(props: Partial<PropsMenuGabarit> = {}) {
  const Menu = await composant();
  const onChoisir = vi.fn();
  render(
    <TooltipProvider>
      <Menu options={OPTIONS} actuel="preuve" onChoisir={onChoisir} {...props} />
    </TooltipProvider>,
  );
  return { onChoisir };
}

function declencheur(): HTMLElement {
  return screen.getByRole("button", { name: /^Gabarit : / });
}

async function ouvrir(utilisateur = userEvent.setup()): Promise<HTMLElement[]> {
  await utilisateur.click(declencheur());
  return screen.findAllByRole("menuitem");
}

function element(elements: HTMLElement[], libelle: string): HTMLElement {
  const trouve = elements.find((e) => (e.textContent ?? "").startsWith(libelle));
  if (!trouve) throw new Error(`élément de menu « ${libelle} » absent`);
  return trouve;
}

function inactif(item: HTMLElement): boolean {
  return item.getAttribute("aria-disabled") === "true" || item.hasAttribute("data-disabled");
}

/** Texte lisible d'un élément : son contenu et sa description accessible (`aria-describedby`). */
function texteLisible(item: HTMLElement): string {
  const decrit = (item.getAttribute("aria-describedby") ?? "")
    .split(/\s+/)
    .filter(Boolean)
    .map((id) => document.getElementById(id)?.textContent ?? "");
  return [item.textContent ?? "", ...decrit].join(" ");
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
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("MenuGabarit", () => {
  // Bug attrapé : le déclencheur affiche l'identifiant technique (« chiffre_heros ») ou ne dit
  // pas quel gabarit est en place.
  it("nomme le gabarit actuel en français sur son déclencheur", async () => {
    await rendre({ actuel: "chiffre_heros" });

    expect(declencheur().getAttribute("aria-label") ?? declencheur().textContent).toMatch(
      /^Gabarit : Chiffre héros/,
    );
  });

  // Bug attrapé (critère web) : les gabarits impossibles sont cachés au lieu d'être grisés, ou
  // l'ordre du serveur est réécrit.
  it("liste tous les gabarits reçus, dans l'ordre, en français", async () => {
    await rendre();

    const elements = await ouvrir();

    expect(elements.map((e) => e.textContent ?? "")).toEqual([
      expect.stringMatching(/^Synthèse/),
      expect.stringMatching(/^Chiffre héros/),
      expect.stringMatching(/^Preuve/),
      expect.stringMatching(/^Comparaison/),
      expect.stringMatching(/^Recommandation/),
    ]);
  });

  // Bug attrapé (critère web) : un impossible reste actif, ou s'affiche grisé sans sa raison, ou
  // avec une raison recalculée par le web au lieu de celle reçue de Python.
  it("grise les impossibles et affiche la raison reçue telle quelle", async () => {
    await rendre();

    const elements = await ouvrir();
    const comparaison = element(elements, "Comparaison");
    const recommandation = element(elements, "Recommandation");

    expect(inactif(comparaison)).toBe(true);
    expect(inactif(recommandation)).toBe(true);
    expect(texteLisible(comparaison)).toContain(RAISON_COMPARAISON);
    expect(texteLisible(recommandation)).toContain(RAISON_RECOMMANDATION);
  });

  // Bug attrapé : un possible affiché grisé (lecture inversée de `possible`) ou portant la
  // raison d'un autre gabarit.
  it("laisse les possibles actifs et sans raison", async () => {
    await rendre();

    const elements = await ouvrir();

    for (const libelle of ["Synthèse", "Chiffre héros", "Preuve"]) {
      const item = element(elements, libelle);
      expect(inactif(item), libelle).toBe(false);
      expect(texteLisible(item), libelle).not.toContain("raison du test");
    }
  });

  // Bug attrapé : le choix est remonté avec le libellé (« Chiffre héros ») au lieu de
  // l'identifiant attendu par `publier_edition`.
  it("remonte l'identifiant du gabarit possible choisi", async () => {
    const { onChoisir } = await rendre();
    const utilisateur = userEvent.setup();

    const elements = await ouvrir(utilisateur);
    await utilisateur.click(element(elements, "Chiffre héros"));

    expect(onChoisir).toHaveBeenCalledTimes(1);
    expect(onChoisir).toHaveBeenCalledWith("chiffre_heros");
  });

  // Bug attrapé : un clic sur un gabarit grisé l'envoie quand même ; le serveur le refuse et
  // l'aperçu affiche une erreur au lieu de rien.
  it("n'appelle rien quand on clique un gabarit impossible", async () => {
    const { onChoisir } = await rendre();
    // Sans le contrôle de `pointer-events`, le clic atteint vraiment l'élément : le test ne passe
    // pas parce qu'un style `pointer-events: none` aurait bloqué le clic simulé.
    const utilisateur = userEvent.setup({ pointerEventsCheck: 0 });

    const elements = await ouvrir(utilisateur);
    await utilisateur.click(element(elements, "Comparaison"));

    expect(onChoisir).not.toHaveBeenCalled();
  });
});
