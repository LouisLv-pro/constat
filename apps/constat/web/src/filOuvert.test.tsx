// @vitest-environment jsdom
import { cleanup, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  conversation,
  monterApp,
  nettoyer,
  preparerDom,
  serveurFils,
  serveurProjets,
} from "@/features/projets/harnaisBarre";

// Essai réel du 2026-12-22 : recharger la page fermait la conversation ouverte.

vi.mock("@/features/chat/Chat", () => ({
  Chat: (props: {
    projet: string;
    threadId: string | null;
    onNouvelleConversation: () => void;
  }) => (
    <section aria-label="Conversation" data-projet={props.projet} data-fil={props.threadId ?? ""}>
      <button type="button" onClick={props.onNouvelleConversation}>
        Repartir de zéro
      </button>
    </section>
  ),
}));
vi.mock("@/features/support/Support", () => ({ Support: () => null }));
vi.mock("@/features/parametres/Parametres", () => ({ Parametres: () => null }));
vi.mock("@/features/palette/PilotagePalette", () => ({ PilotagePalette: () => null }));
vi.mock("@/features/depot/DepotFenetre", () => ({ DepotFenetre: () => null }));

/** Même onglet : la page repart, le stockage de l'onglet reste. */
async function recharger() {
  cleanup();
  await monterApp();
  await screen.findByRole("region", { name: "Conversation" });
}

async function ouvrirLeFil() {
  await userEvent.click(await screen.findByRole("button", { name: /^CA par ville/ }));
  await waitFor(() => expect(conversation().dataset.fil).toBe("fil-ancien"));
}

beforeEach(async () => {
  preparerDom({ dernierProjet: "ventes" });
  serveurFils();
  serveurProjets();
  await monterApp();
});

afterEach(nettoyer);

describe("conversation ouverte au rechargement", () => {
  // Bug attrapé : le rechargement ramène à une conversation vide.
  it("rouvre la conversation ouverte dans cet onglet", async () => {
    await ouvrirLeFil();

    await recharger();

    expect(conversation().dataset.fil).toBe("fil-ancien");
  });

  // Bug attrapé : une conversation quittée pour une nouvelle revient au rechargement.
  it("reste sur une nouvelle conversation si on venait d'en ouvrir une", async () => {
    await ouvrirLeFil();
    await userEvent.click(screen.getByRole("button", { name: "Repartir de zéro" }));
    await waitFor(() => expect(conversation().dataset.fil).toBe(""));

    await recharger();

    expect(conversation().dataset.fil).toBe("");
  });

  // Bug attrapé : la conversation d'un projet s'ouvre dans un autre.
  it("n'ouvre pas la conversation d'un autre projet", async () => {
    await ouvrirLeFil();
    cleanup();
    window.localStorage.setItem(
      "constat:interface:v1",
      JSON.stringify({ version: 1, dernierProjet: "stocks" }),
    );

    await monterApp();

    await waitFor(() => expect(conversation().dataset.projet).toBe("stocks"));
    expect(conversation().dataset.fil).toBe("");
  });
});
