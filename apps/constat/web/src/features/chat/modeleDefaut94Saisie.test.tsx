// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { SaisieMessage } from "./SaisieMessage";

// Spec 94, « Envoyer sans modèle » : tant que le modèle par défaut reste à choisir, Entrée n'envoie
// pas et le texte est gardé. `raisonBloquee` : la raison, ou `null` quand l'envoi est permis.

interface PropsSaisie {
  value: string;
  onChange: (valeur: string) => void;
  documents: [];
  onEnvoyer: () => void;
  raisonBloquee?: string | null;
}

const Saisie = SaisieMessage as ComponentType<PropsSaisie>;

function Banc({ raison, onEnvoyer }: { raison: string | null; onEnvoyer: () => void }) {
  const [valeur, setValeur] = useState("");
  return (
    <TooltipProvider>
      <Saisie
        value={valeur}
        onChange={setValeur}
        documents={[]}
        onEnvoyer={onEnvoyer}
        raisonBloquee={raison}
      />
    </TooltipProvider>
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
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("SaisieMessage, envoi bloqué", () => {
  // Bug attrapé : seul le bouton est désactivé, Entrée envoie quand même et le tour échoue sur une
  // erreur de clé ; ou le champ est vidé, et la question est à retaper après le choix.
  it("Entrée garde le texte sans l'envoyer, puis l'envoie une fois un modèle choisi", async () => {
    const user = userEvent.setup();
    const onEnvoyer = vi.fn<() => void>();
    const { rerender } = render(<Banc raison="Choisis d'abord un modèle." onEnvoyer={onEnvoyer} />);
    const champ = screen.getByRole<HTMLTextAreaElement>("combobox", { name: "Message" });

    await user.type(champ, "CA par ville ?{Enter}");

    expect(onEnvoyer).not.toHaveBeenCalled();
    expect(champ.value).toBe("CA par ville ?");

    rerender(<Banc raison={null} onEnvoyer={onEnvoyer} />);
    await user.type(champ, "{Enter}");
    expect(onEnvoyer).toHaveBeenCalledTimes(1);
    expect(champ.value).toBe("CA par ville ?");
  });
});
