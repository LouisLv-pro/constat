// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Infobulle } from "./Infobulle";

// Relecture des specs 67 et 68 : l'infobulle ne double pas l'annonce du nom du contrôle, et ne
// s'ouvre au focus que si ce focus vient du clavier (pas d'un focus rendu après un clic).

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

describe("Infobulle, annonce", () => {
  // Bug attrapé : `TooltipTrigger` pose `aria-describedby` vers l'infobulle à l'ouverture ; un
  // lecteur d'écran lit le libellé deux fois (nom, puis description identique).
  it("ne décrit pas le contrôle quand elle répète son nom", async () => {
    render(
      <TooltipProvider>
        <Infobulle libelle="Paramètres">
          <button type="button" aria-label="Paramètres">
            P
          </button>
        </Infobulle>
      </TooltipProvider>,
    );

    await userEvent.setup().tab();

    expect(screen.getByRole("tooltip")).not.toBeNull();
    expect(screen.getByRole("button").hasAttribute("aria-describedby")).toBe(false);
  });

  // Bug attrapé : `annoncee={false}` laisse `Slot` concaténer l'id de l'infobulle à la description
  // propre du contrôle (raison d'un verrou), lue alors deux fois.
  it("garde la seule description propre du contrôle avec `annoncee={false}`", async () => {
    render(
      <TooltipProvider>
        <span id="raison">Verrouillé par l'agent</span>
        <Infobulle libelle="Verrouillé par l'agent" annoncee={false}>
          <button type="button" aria-label="Réflexion" aria-describedby="raison">
            R
          </button>
        </Infobulle>
      </TooltipProvider>,
    );

    await userEvent.setup().tab();

    expect(screen.getByRole("tooltip")).not.toBeNull();
    expect(screen.getByRole("button").getAttribute("aria-describedby")).toBe("raison");
  });

  // Témoin : un raccourci ajoute une information, l'infobulle décrit alors le contrôle.
  it("décrit le contrôle quand elle ajoute un raccourci", async () => {
    render(
      <TooltipProvider>
        <Infobulle libelle="Arrêter le tour" raccourci="Mod+.">
          <button type="button" aria-label="Arrêter">
            A
          </button>
        </Infobulle>
      </TooltipProvider>,
    );

    await userEvent.setup().tab();

    const description = screen.getByRole("button").getAttribute("aria-describedby") ?? "";
    expect(description).not.toBe("");
    expect(document.getElementById(description)?.textContent).toContain("Arrêter le tour");
  });
});

describe("Infobulle, ouverture au focus", () => {
  // Bug attrapé : une modale ou un menu fermé à la souris rend le focus à son déclencheur ;
  // l'infobulle s'ouvre alors et reste affichée sans que l'utilisateur ait touché le clavier.
  it("ne s'ouvre pas au focus qui suit un geste de pointeur", () => {
    render(
      <TooltipProvider>
        <Infobulle libelle="Paramètres">
          <button type="button" aria-label="Paramètres">
            P
          </button>
        </Infobulle>
      </TooltipProvider>,
    );
    const bouton = screen.getByRole("button");

    fireEvent.pointerDown(document.body);
    act(() => bouton.focus());

    expect(document.activeElement).toBe(bouton);
    expect(screen.queryByRole("tooltip")).toBeNull();
  });

  // Témoin : au clavier, le même focus ouvre l'infobulle.
  it("s'ouvre au focus qui suit une touche", () => {
    render(
      <TooltipProvider>
        <Infobulle libelle="Paramètres">
          <button type="button" aria-label="Paramètres">
            P
          </button>
        </Infobulle>
      </TooltipProvider>,
    );

    fireEvent.keyDown(document.body, { key: "Tab" });
    act(() => screen.getByRole("button").focus());

    expect(screen.getByRole("tooltip")).not.toBeNull();
  });
});
