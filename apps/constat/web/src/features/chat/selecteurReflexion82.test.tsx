// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";

// Spec 82 : le sélecteur « Réflexion » de la barre d'actions s'affiche pour tout modèle (amende la
// spec 61, qui le cachait sans niveau). Sans niveau : « Auto », inactif, avec l'infobulle « Ce
// modèle ne déclare pas de niveau de réflexion. ». DeepSeek Flash (fiche : `low`, `high`, `max`,
// défaut `high`) : actif, avec Légère, Poussée et Maximale.
//
// Forme fixée par ces tests (rôles ARIA, pas la bibliothèque) : props actuelles de
// `SelecteurReflexion` ; le déclencheur est un bouton nommé « Réflexion : <libellé> » ; inactif,
// il porte `aria-disabled="true"` (pas `disabled`) et le menu ne s'ouvre pas ; l'infobulle porte le
// rôle `tooltip` et s'ouvre au focus clavier ; les niveaux sont des `menuitemradio`.
// Chargé à l'exécution : un changement de props ne casse pas `tsc` avant l'implémentation.

type Niveau = "low" | "medium" | "high" | "xhigh" | "max";

interface PropsSelecteur {
  niveaux: readonly string[];
  defaut: string | null;
  defautHarnais?: string | null;
  courant: Niveau | null;
  niveauAgent: string | null;
  compact: boolean;
  disabled?: boolean;
  onChoisir: (niveau: Niveau | null) => void;
}

const INFOBULLE_SANS_NIVEAU = "Ce modèle ne déclare pas de niveau de réflexion.";
const CHEMIN = "./SelecteurReflexion";

async function composant(): Promise<ComponentType<PropsSelecteur>> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as {
    SelecteurReflexion?: ComponentType<PropsSelecteur>;
  };
  if (!module.SelecteurReflexion) throw new Error("SelecteurReflexion absent");
  return module.SelecteurReflexion;
}

async function rendre(props: Partial<PropsSelecteur>) {
  const Selecteur = await composant();
  const onChoisir = vi.fn();
  render(
    <TooltipProvider>
      <Selecteur
        niveaux={[]}
        defaut={null}
        courant={null}
        niveauAgent={null}
        compact={false}
        onChoisir={onChoisir}
        {...props}
      />
    </TooltipProvider>,
  );
  return { onChoisir };
}

function declencheur(): HTMLElement {
  return screen.getByRole("button", { name: /^Réflexion : / });
}

// `aria-disabled` et non `disabled` : le bouton doit rester focalisable pour que l'infobulle qui
// explique l'inactivité soit lisible au clavier.
function inactif(bouton: HTMLElement): boolean {
  return bouton.getAttribute("aria-disabled") === "true";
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

describe("sélecteur « Réflexion » d'un modèle sans niveau", () => {
  // Bug attrapé : le composant rend `null` sans niveau (spec 61) : l'utilisateur de DeepSeek
  // Chat ne voit pas qu'il n'y a rien à régler et cherche le réglage.
  it("s'affiche avec « Auto » et reste inactif", async () => {
    await rendre({ niveaux: [] });

    const bouton = declencheur();

    expect(bouton.getAttribute("aria-label") ?? bouton.textContent).toMatch(/Réflexion : Auto/);
    expect(inactif(bouton)).toBe(true);
  });

  // Bug attrapé : un sélecteur affiché mais ouvrable, avec un menu vide ou « Auto » seul, dont le
  // choix n'a aucun effet.
  it("n'ouvre pas de menu au clic", async () => {
    const { onChoisir } = await rendre({ niveaux: [] });

    await userEvent.setup().click(declencheur());

    expect(screen.queryAllByRole("menuitemradio")).toEqual([]);
    expect(onChoisir).not.toHaveBeenCalled();
  });

  // Bug attrapé : l'infobulle répète « Réflexion : Auto » sans dire pourquoi le contrôle est
  // inactif, ou la raison n'est lisible que pour un lecteur d'écran.
  it("explique dans son infobulle que le modèle ne déclare pas de niveau", async () => {
    await rendre({ niveaux: [] });

    await userEvent.setup().tab();

    expect(document.activeElement).toBe(declencheur());
    expect(screen.getByRole("tooltip").textContent).toContain(INFOBULLE_SANS_NIVEAU);
  });
});

describe("sélecteur « Réflexion » de DeepSeek Flash", () => {
  // Bug attrapé : Flash est traité comme un modèle sans niveau (inactif), ou reçoit les cinq
  // niveaux (Moyenne et Très poussée, que DeepSeek ramène à Poussée).
  it("est actif et propose Auto, Légère, Poussée et Maximale", async () => {
    await rendre({ niveaux: ["low", "high", "max"], defaut: "high" });

    const bouton = declencheur();
    expect(inactif(bouton)).toBe(false);
    await userEvent.setup().click(bouton);

    const options = await screen.findAllByRole("menuitemradio");
    const libelles = options.map((o) => o.textContent ?? "");
    expect(libelles).toHaveLength(4);
    expect(libelles[0]).toMatch(/^Auto/);
    expect(libelles.slice(1)).toEqual(["Légère", "Poussée", "Maximale"]);
  });

  // Bug attrapé : le choix de « Maximale » n'est pas remonté (le niveau ne part jamais).
  it("remonte le niveau choisi", async () => {
    const { onChoisir } = await rendre({ niveaux: ["low", "high", "max"], defaut: "high" });
    const utilisateur = userEvent.setup();

    await utilisateur.click(declencheur());
    await utilisateur.click(await screen.findByRole("menuitemradio", { name: "Maximale" }));

    expect(onChoisir).toHaveBeenCalledWith("max");
  });
});
