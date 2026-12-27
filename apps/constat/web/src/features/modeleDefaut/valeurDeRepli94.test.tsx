// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { BoutonEnvoi } from "@/features/chat/BoutonEnvoi";
import { SelecteurModele } from "@/features/chat/ChoixModele";
import {
  enregistrerReglages,
  peutEnregistrer,
  sansValeurDeRepli,
} from "@/features/parametres/reglagesFormulaire";
import type { ListeModeles, ModeleCatalogue, Reglage } from "@/lib/projets";

// Spec 94 : la valeur de repli du code (Sonnet) n'est pas un choix, mais elle reste choisissable
// quand sa clé est posée. Et le bouton « Envoyer » bloqué dit pourquoi.

const SONNET = "openrouter:anthropic/claude-sonnet-5.5";
const OPENROUTER = { id: "openrouter", nom: "OpenRouter" };

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView = vi.fn();
  Element.prototype.hasPointerCapture = vi.fn(() => false);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("valeur de repli choisie", () => {
  // Bug attrapé : Sonnet, déjà en usage par repli, compte comme « inchangé » : impossible de
  // l'enregistrer comme modèle par défaut.
  it("s'enregistre dans Général", async () => {
    const reglage: Reglage = {
      nom: "MODEL",
      libelle: "Modèle par défaut",
      valeur: SONNET,
      defaut: SONNET,
      source: "defaut",
      type: "liste",
      min: null,
      max: null,
      choix: [SONNET],
    };
    const definir = vi.fn(async () => ({}));
    const reglages = sansValeurDeRepli([reglage]);

    expect(peutEnregistrer(reglages, { MODEL: SONNET })).toBe(true);
    await enregistrerReglages(reglages, { MODEL: SONNET }, definir);
    expect(definir).toHaveBeenCalledWith({ MODEL: SONNET });
  });

  // Bug attrapé : le sélecteur tient Sonnet pour le modèle retenu : le choisir pour la
  // conversation ne fait rien, et l'envoi reste bloqué.
  it("se choisit pour la conversation", async () => {
    const user = userEvent.setup();
    const onChoisir = vi.fn();
    const catalogue = {
      modeles: [
        {
          id: SONNET,
          nom: "Claude Sonnet 5.5",
          capacites_inconnues: false,
          permis: true,
          disponible: true,
          fournisseur: OPENROUTER,
        } as ModeleCatalogue,
      ],
      defaut: SONNET,
      defaut_etat: { etat: "a_choisir", raison: null, fixe: false },
    } as unknown as ListeModeles;
    render(
      <TooltipProvider>
        <SelecteurModele
          catalogue={catalogue}
          sensible={false}
          modeleAgent={null}
          modeleFil={null}
          modeleProjet={null}
          nombreMessages={0}
          onChoisir={onChoisir}
        />
      </TooltipProvider>,
    );

    await user.click(screen.getByRole("button", { name: "Modèle : à choisir" }));
    expect(screen.queryByLabelText("Modèle retenu")).toBeNull();
    await user.click(screen.getByRole("option", { name: /Claude Sonnet 5\.5/ }));

    expect(onChoisir).toHaveBeenCalledWith(SONNET, null);
  });
});

describe("BoutonEnvoi, envoi bloqué", () => {
  function monter(valeur: string, tourEnCours: boolean) {
    const onSubmit = vi.fn();
    render(
      <TooltipProvider>
        <form onSubmit={onSubmit}>
          <BoutonEnvoi
            valeur={valeur}
            saisieBloquee={false}
            tourEnCours={tourEnCours}
            onArreter={() => {}}
            raisonBloquee="Choisis d'abord un modèle par défaut."
          />
        </form>
      </TooltipProvider>,
    );
    return onSubmit;
  }

  // Bug attrapé : le bouton envoie quand même, ou il est grisé sans dire pourquoi.
  it("n'envoie pas et porte sa raison en description", async () => {
    const user = userEvent.setup();
    const onSubmit = monter("CA par ville ?", false);

    const bouton = screen.getByRole("button", {
      name: "Envoyer",
      description: "Choisis d'abord un modèle par défaut.",
    });
    expect(bouton.getAttribute("aria-disabled")).toBe("true");
    await user.click(bouton);
    expect(onSubmit).not.toHaveBeenCalled();
  });

  // Bug attrapé : un tour déjà parti ne peut plus être arrêté.
  it("laisse « Arrêter » actif", () => {
    monter("", true);
    const bouton = screen.getByRole<HTMLButtonElement>("button", { name: "Arrêter" });
    expect(bouton.disabled).toBe(false);
    expect(bouton.getAttribute("aria-disabled")).toBeNull();
  });
});
