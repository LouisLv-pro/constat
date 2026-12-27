// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { Reglage, SourceReglage } from "@/lib/projets";
import { General } from "./RubriqueGeneral";

// Spec 94 : dans la rubrique Général, le réglage `MODEL` n'a pas de défaut à montrer ni à
// rétablir. Un second réglage, modifié par l'utilisateur, sert de témoin : lui garde les deux.
// Seul le réseau est simulé (`lireReglages`, `listerModeles`).

const { lireReglages } = vi.hoisted(() => ({ lireReglages: vi.fn<() => Promise<unknown>>() }));

vi.mock("@/lib/projets", async (importOriginal) => {
  const original = await importOriginal<Record<string, unknown>>();
  return {
    ...original,
    lireReglages,
    listerModeles: vi.fn(() => Promise.reject(new Error("hors sujet"))),
  };
});

const SONNET = "openrouter:anthropic/claude-sonnet-5.5";
const OPUS = "anthropic:claude-opus-5-5";
const HAIKU = "anthropic:claude-haiku-5-5";

const APPELS: Reglage = {
  nom: "MAX_APPELS_MODELE_PAR_TOUR",
  libelle: "Appels du modèle par tour",
  valeur: 12,
  defaut: 30,
  source: "utilisateur",
  type: "entier",
  min: 1,
  max: 200,
  choix: null,
};

async function monter(valeur: string, source: SourceReglage): Promise<HTMLElement> {
  const model: Reglage = {
    nom: "MODEL",
    libelle: "Modèle par défaut",
    valeur,
    defaut: SONNET,
    source,
    type: "liste",
    min: null,
    max: null,
    choix: [OPUS, HAIKU],
  };
  lireReglages.mockResolvedValue({
    reglages: [model, APPELS],
    ignores: [],
    cles: [],
    versions: {},
  });
  render(
    <TooltipProvider>
      <General />
    </TooltipProvider>,
  );
  return screen.findByRole("combobox", { name: "Modèle par défaut" });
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

describe("rubrique Général, modèle par défaut", () => {
  // Bug attrapé : la valeur de repli, absente des choix, laisse un champ vide ; ou Sonnet est
  // affiché comme un choix que l'utilisateur n'a pas fait.
  it("affiche « À choisir » tant que rien n'est choisi, sans nommer Sonnet", async () => {
    const champ = await monter(SONNET, "defaut");

    expect(champ.textContent).toBe("À choisir");
    expect(document.body.textContent).not.toContain("claude-sonnet");
  });

  // Bug attrapé : « Rétablir le défaut » remet en silence un modèle payant jamais choisi ; ou le
  // bouton disparaît aussi des autres réglages.
  it("un modèle choisi n'a ni « Défaut : » ni « Rétablir le défaut », les autres réglages si", async () => {
    const champ = await monter(OPUS, "utilisateur");

    expect(champ.textContent).toContain(OPUS);
    expect(screen.getAllByText(/Défaut :/)).toHaveLength(1);
    const boutons = screen.getAllByRole("button", { name: /^Rétablir le défaut/ });
    expect(boutons.map((b) => b.getAttribute("aria-label"))).toEqual([
      "Rétablir le défaut : Appels du modèle par tour",
    ]);
  });
});
