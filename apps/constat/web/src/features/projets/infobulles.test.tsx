// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentType, ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BandeIcones } from "./BandeIcones";

// Spec 68 : une infobulle au thème remplace le `title` des boutons d'icône. Elle s'ouvre au focus
// clavier, sans délai, et se ferme à Échap. Le nom accessible du bouton n'en dépend pas.
// Exemple pris : la bande d'icônes de la barre repliée (deux boutons d'icône, props simples).
//
// Forme supposée : `@/components/ui/tooltip` (composant shadcn) exporte `TooltipProvider`, posé
// une fois à la racine de l'app ; le test le pose autour de la bande. L'infobulle ouverte porte
// `role="tooltip"` (Radix). Chargé à l'exécution : tant qu'il manque, le test échoue seul.

type Fournisseur = ComponentType<{ children: ReactNode }>;
const CHEMIN_INFOBULLE = "../../components/ui/tooltip";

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

async function monterBande() {
  const Racine =
    (await fournisseur()) ?? (({ children }: { children: ReactNode }) => <>{children}</>);
  render(
    <Racine>
      <BandeIcones onDeplier={() => {}} onOuvrirParametres={() => {}} />
    </Racine>,
  );
}

describe("infobulles des boutons d'icône", () => {
  // Bug attrapé : l'infobulle ne s'ouvre qu'au survol (comme `title`), jamais pour qui navigue au
  // clavier ; ou elle ne se ferme pas à Échap et masque ce qu'il y a dessous.
  it("s'ouvre au focus clavier et se ferme à Échap", async () => {
    expect(await fournisseur(), "@/components/ui/tooltip absent").not.toBeNull();
    await monterBande();
    const user = userEvent.setup();

    await user.tab();

    const bouton = screen.getByRole("button", { name: "Déplier la barre du projet" });
    expect(document.activeElement).toBe(bouton);
    expect(screen.getByRole("tooltip").textContent).toContain("Déplier la barre du projet");

    await user.keyboard("{Escape}");

    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(document.activeElement).toBe(bouton);
  });

  // Bug attrapé : le libellé est déplacé dans l'infobulle et l'`aria-label` retiré ; tant que
  // l'infobulle est fermée, le bouton n'a plus de nom pour un lecteur d'écran.
  it("donne à chaque bouton d'icône son nom accessible, infobulle fermée", async () => {
    await monterBande();

    expect(screen.queryByRole("tooltip")).toBeNull();
    expect(screen.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "Déplier la barre du projet",
      "Paramètres",
    ]);
  });

  // Bug attrapé : à l'ouverture, le nom du bouton devient le texte de l'infobulle (raccourci
  // compris) au lieu de rester son libellé.
  it("garde le même nom accessible quand l'infobulle est ouverte", async () => {
    expect(await fournisseur(), "@/components/ui/tooltip absent").not.toBeNull();
    await monterBande();
    const user = userEvent.setup();

    await user.tab();
    await user.tab();

    expect(screen.getByRole("tooltip")).not.toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Paramètres" }));
  });
});
