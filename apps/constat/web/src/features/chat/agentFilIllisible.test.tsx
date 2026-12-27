// @vitest-environment jsdom
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { BaseMessage, HumanMessage } from "@langchain/core/messages";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { nettoyer, preparerDom, serveurFils } from "@/features/projets/harnaisBarre";
import * as projets from "@/lib/projets";
import { Chat } from "./Chat";

// Spec 20 : l'agent d'un fil rouvert restreint ses outils et fixe son modèle. Tant que l'état du fil
// n'a pas été lu, `agent_utilisateur: null` lui rendrait tous les outils sans que rien ne le dise :
// la clé n'est pas envoyée, le serveur garde l'agent.

interface Flux {
  messages: BaseMessage[];
  isLoading: boolean;
  values: Record<string, unknown>;
  error: unknown;
}
type Envoi = Record<string, unknown> & { messages?: HumanMessage[] };

const faux = vi.hoisted(() => ({
  flux: null as unknown,
  abonnes: new Set<() => void>(),
  submit: null as unknown,
  statut: undefined as "failed" | undefined,
}));

vi.mock("@langchain/react", async (original) => {
  const { useSyncExternalStore } = await import("react");
  return {
    ...(await original<Record<string, unknown>>()),
    useStream: () => ({
      ...useSyncExternalStore(
        (surChangement) => {
          faux.abonnes.add(surChangement);
          return () => faux.abonnes.delete(surChangement);
        },
        () => faux.flux as Flux,
      ),
      toolCalls: [],
      interrupt: undefined,
      isThreadLoading: false,
      submit: faux.submit,
      stop: async () => {},
    }),
    useMessageMetadata: () => ({ optimisticStatus: faux.statut }),
  };
});

const submit = vi.fn<(entree: Envoi) => Promise<void>>();
const envois = () => submit.mock.calls.map(([entree]) => entree);

function changerFlux(champs: Partial<Flux>) {
  act(() => {
    faux.flux = { ...(faux.flux as Flux), ...champs };
    faux.abonnes.forEach((prevenir) => prevenir());
  });
}

async function ouvrir(fil: string | null, flux: Partial<Flux>) {
  faux.flux = { messages: [], isLoading: false, values: {}, error: undefined, ...flux };
  const rien = () => {};
  render(
    <TooltipProvider>
      <Chat
        projet="ventes"
        threadId={fil}
        onCree={rien}
        onArtefact={rien}
        onOuvrirSupport={rien}
        onNouvelleConversation={rien}
        onMemoire={rien}
      />
    </TooltipProvider>,
  );
  // Le sélecteur n'apparaît qu'une fois la liste des agents lue.
  await screen.findByRole("combobox", { name: /^Agent : / });
}

function envoyer(texte: string) {
  const champ = screen.getByRole("combobox", { name: "Message" });
  fireEvent.change(champ, { target: { value: texte } });
  fireEvent.click(screen.getByRole("button", { name: "Envoyer" }));
}

const LECTURE_EN_ECHEC = { error: new TypeError("Failed to fetch") };
// Ce que le SDK écrit dans l'état dès l'envoi, avant toute réponse : ce n'est pas l'état du fil.
const ETAT_ANTICIPE = { projet: "ventes", modele: null };

beforeEach(() => {
  faux.statut = undefined;
  submit.mockReset().mockResolvedValue(undefined);
  faux.submit = submit;
  preparerDom();
  serveurFils();
  const agent = { nom: "lecteur", description: "", skill: "bilan", outils: ["interroger"] };
  projets.definirClient({
    runs: {
      wait: async (_fil, _assistant, charge) => {
        const { action } = charge?.input as { action: string };
        const resultat = action === "lister_agents" ? [agent] : action === "lister" ? [] : null;
        return { ok: true, erreur: null, resultat };
      },
    },
  });
});
afterEach(nettoyer);

describe("agent d'un fil dont la lecture a échoué", () => {
  it("un envoi laisse son agent au fil, « Réessayer » aussi", async () => {
    await ouvrir("fil-ancien", LECTURE_EN_ECHEC);
    envoyer("CA par ville ?");
    await waitFor(() => expect(envois()).toHaveLength(1));

    faux.statut = "failed";
    changerFlux({ messages: envois()[0]?.messages, values: ETAT_ANTICIPE, ...LECTURE_EN_ECHEC });
    fireEvent.click(await screen.findByRole("button", { name: "Réessayer" }));

    await waitFor(() => expect(envois()).toHaveLength(2));
    for (const envoi of envois()) {
      expect(envoi).toMatchObject({ projet: "ventes" });
      expect(envoi).not.toHaveProperty("agent_utilisateur");
      // Un `modele: null` rendrait le fil au modèle par défaut, peut-être chez un autre fournisseur.
      expect(envoi).not.toHaveProperty("modele");
    }
  });

  it("un message de la file laisse son agent au fil", async () => {
    await ouvrir("fil-ancien", { isLoading: true, values: ETAT_ANTICIPE });
    envoyer("Et par mois ?");
    expect(screen.getByRole("region", { name: "File de messages" })).toBeTruthy();

    changerFlux({ isLoading: false });

    await waitFor(() => expect(envois()).toHaveLength(1));
    expect(envois()[0]).not.toHaveProperty("agent_utilisateur");
  });

  // Bug attrapé : la clé n'est plus jamais envoyée, et l'agent du tour d'avant ne se quitte plus.
  it.each([
    ["l'état du fil est lu", "fil-ancien", { agent_utilisateur: "lecteur" }, "lecteur"],
    ["le fil lu a l'analyste", "fil-ancien", { agent_utilisateur: null }, null],
    ["le fil est neuf", null, {}, null],
  ])("la clé part quand %s", async (_cas, fil, values, attendu) => {
    await ouvrir(fil, { values });
    envoyer("CA par ville ?");

    await waitFor(() => expect(envois()).toHaveLength(1));
    expect(envois()[0]).toHaveProperty("agent_utilisateur", attendu);
  });
});
