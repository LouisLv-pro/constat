// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { BoutonEnvoi } from "./BoutonEnvoi";

// Relecture de la spec 67 : le clic qui envoie fait passer le même bouton à « Arrêter ». Un
// double-clic sur « Envoyer » ne doit pas arrêter le tour qui vient de partir.

beforeEach(() => {
  vi.useFakeTimers();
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
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function monter() {
  const onArreter = vi.fn();
  const vue = (valeur: string, tourEnCours: boolean) => (
    <TooltipProvider>
      <form onSubmit={(e) => e.preventDefault()}>
        <BoutonEnvoi
          valeur={valeur}
          saisieBloquee={false}
          tourEnCours={tourEnCours}
          onArreter={onArreter}
        />
      </form>
    </TooltipProvider>
  );
  const rendu = render(vue("CA par ville ?", false));
  // Le premier clic envoie : le brouillon se vide et le tour démarre.
  rendu.rerender(vue("", true));
  return onArreter;
}

describe("bouton d'envoi, double-clic", () => {
  // Bug attrapé : le second clic d'un double-clic sur « Envoyer » tombe sur « Arrêter ».
  it("ignore un clic dans les 300 ms qui suivent la bascule vers « Arrêter »", () => {
    const onArreter = monter();

    fireEvent.click(screen.getByRole("button", { name: "Arrêter" }), { detail: 1 });

    expect(onArreter).not.toHaveBeenCalled();
  });

  // Bug attrapé : un double-clic lent (au-delà du délai) arrête quand même le tour.
  it("ignore le second clic d'un double-clic", () => {
    const onArreter = monter();
    act(() => {
      vi.advanceTimersByTime(300);
    });

    fireEvent.click(screen.getByRole("button", { name: "Arrêter" }), { detail: 2 });

    expect(onArreter).not.toHaveBeenCalled();
  });

  // Témoin : passé le délai, un clic simple arrête le tour.
  it("arrête le tour au clic simple, une fois armé", () => {
    const onArreter = monter();
    act(() => {
      vi.advanceTimersByTime(300);
    });

    fireEvent.click(screen.getByRole("button", { name: "Arrêter" }), { detail: 1 });

    expect(onArreter).toHaveBeenCalledTimes(1);
  });
});
