// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentType, ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// Spec 67, « Bouton d'envoi et d'arrêt » : un seul bouton, dont l'icône passe de la flèche au
// carré quand un tour démarre. Le libellé accessible suit l'état, le focus reste sur le bouton.
// Spec 68 : son infobulle d'arrêt affiche le raccourci après le libellé, selon la plateforme
// (« Arrêter le tour ⌘. » sur macOS, « Ctrl+. » ailleurs).
//
// Forme fixée par ces tests (`Chat`, branché au flux réseau, est trop lourd à monter) :
// - `features/chat/BoutonEnvoi.tsx` exporte `BoutonEnvoi({ valeur, saisieBloquee, tourEnCours,
//   onArreter })`. Hors tour : bouton `submit` du formulaire, nom « Envoyer », règles de
//   `boutonEnvoyer` (saisie.ts). Tour en cours et champ vide : même nœud, nom « Arrêter »,
//   actif, un clic appelle `onArreter` sans soumettre le formulaire.
// - Infobulles : `@/components/ui/tooltip` (shadcn) exporte `TooltipProvider`, posé une fois à la
//   racine ; le test l'ajoute autour du bouton.
// Le cas « tour en cours et champ rempli » (file de messages, spec 09) n'est pas tranché par la
// spec 67 : il n'est pas testé ici.
// Chargés à l'exécution : tant qu'ils manquent, chaque test échoue, pas la compilation.

interface PropsBouton {
  valeur: string;
  saisieBloquee: boolean;
  tourEnCours: boolean;
  onArreter: () => void;
}

const CHEMIN_BOUTON = "./BoutonEnvoi";
const CHEMIN_INFOBULLE = "../../components/ui/tooltip";

type Fournisseur = ComponentType<{ children: ReactNode }>;

/** Le fournisseur d'infobulles s'il existe ; sans lui, les tests d'infobulle échouent seuls. */
async function fournisseur(): Promise<Fournisseur | null> {
  try {
    const module = (await import(/* @vite-ignore */ CHEMIN_INFOBULLE)) as {
      TooltipProvider?: Fournisseur;
    };
    return module.TooltipProvider ?? null;
  } catch {
    return null;
  }
}

async function charger() {
  const bouton = (await import(/* @vite-ignore */ CHEMIN_BOUTON)) as {
    BoutonEnvoi?: ComponentType<PropsBouton>;
  };
  expect(typeof bouton.BoutonEnvoi).toBe("function");
  const TooltipProvider = await fournisseur();
  return {
    BoutonEnvoi: bouton.BoutonEnvoi as ComponentType<PropsBouton>,
    Racine: TooltipProvider ?? (({ children }: { children: ReactNode }) => <>{children}</>),
  };
}

const AGENT_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 15_0) AppleWebKit/605.1.15";
const AGENT_WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36";

function plateforme(agent: string) {
  vi.spyOn(navigator, "userAgent", "get").mockReturnValue(agent);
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
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function monter(etat: Omit<PropsBouton, "onArreter">, surSoumission = vi.fn()) {
  const { BoutonEnvoi, Racine } = await charger();
  const onArreter = vi.fn();
  const vue = (e: Omit<PropsBouton, "onArreter">) => (
    <Racine>
      <form
        onSubmit={(evenement) => {
          evenement.preventDefault();
          surSoumission();
        }}
      >
        <BoutonEnvoi {...e} onArreter={onArreter} />
      </form>
    </Racine>
  );
  const rendu = render(vue(etat));
  return { onArreter, surSoumission, rerendre: (e: typeof etat) => rendu.rerender(vue(e)) };
}

describe("bouton d'envoi et d'arrêt", () => {
  // Bug attrapé : « Envoyer » est démonté et « Arrêter » monté à sa place ; le focus tombe sur
  // <body> et l'utilisateur au clavier perd sa position.
  it("reste le même élément, garde le focus et devient « Arrêter » quand un tour démarre", async () => {
    const { rerendre } = await monter({
      valeur: "CA par ville ?",
      saisieBloquee: false,
      tourEnCours: false,
    });
    const avant = screen.getByRole("button", { name: "Envoyer" });
    act(() => avant.focus());

    rerendre({ valeur: "", saisieBloquee: false, tourEnCours: true });

    const apres = screen.getByRole("button", { name: "Arrêter" });
    expect(apres).toBe(avant);
    expect(document.activeElement).toBe(avant);
    expect(apres).toHaveProperty("disabled", false);
  });

  // Bug attrapé : le bouton unique garde `type="submit"` pendant le tour ; « Arrêter » soumet le
  // formulaire au lieu d'arrêter le tour.
  it("arrête le tour au clic pendant un tour, sans soumettre le formulaire", async () => {
    const { onArreter, surSoumission } = await monter({
      valeur: "",
      saisieBloquee: false,
      tourEnCours: true,
    });

    fireEvent.click(screen.getByRole("button", { name: "Arrêter" }));

    expect(onArreter).toHaveBeenCalledTimes(1);
    expect(surSoumission).not.toHaveBeenCalled();
  });

  // Spec 68. Bug attrapé : le raccourci est écrit en dur (« ⌘. ») et s'affiche aussi sous Windows.
  it("affiche « ⌘. » dans l'infobulle d'arrêt sur macOS", async () => {
    expect(await fournisseur(), "@/components/ui/tooltip absent").not.toBeNull();
    plateforme(AGENT_MAC);
    await monter({ valeur: "", saisieBloquee: false, tourEnCours: true });

    await userEvent.setup().tab();

    const infobulle = screen.getByRole("tooltip").textContent ?? "";
    expect(infobulle).toMatch(/^Arrêter le tour\s*\(?⌘\.\)?$/);
  });

  // Spec 68. Bug attrapé : la touche Ctrl n'est jamais affichée hors de macOS.
  it("affiche « Ctrl+. » dans l'infobulle d'arrêt hors de macOS", async () => {
    expect(await fournisseur(), "@/components/ui/tooltip absent").not.toBeNull();
    plateforme(AGENT_WINDOWS);
    await monter({ valeur: "", saisieBloquee: false, tourEnCours: true });

    await userEvent.setup().tab();

    const infobulle = screen.getByRole("tooltip").textContent ?? "";
    expect(infobulle).toMatch(/^Arrêter le tour\s*\(?Ctrl\s*\+\s*\.\)?$/);
    expect(infobulle).not.toContain("⌘");
  });
});
