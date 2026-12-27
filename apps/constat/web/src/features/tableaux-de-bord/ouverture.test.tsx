// @vitest-environment jsdom
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AIMessage, HumanMessage, ToolMessage, type BaseMessage } from "@langchain/core/messages";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { TableauDuFil } from "@/features/chat/types";
import App from "@/App";
import { TooltipProvider } from "@/components/ui/tooltip";
import { BILAN, nettoyer, preparerDom, serveurFils } from "@/features/projets/harnaisBarre";
import { definirClient, type FicheTableau, type VignetteLue } from "@/lib/projets";
import { mesurer, tableau, vignette } from "./harnaisTableaux";

// Spec 112 : un tableau de bord dans l'app, à côté de la conversation. L'app entière est montée ; seuls
// le flux, les serveurs et le panneau d'un support sont faux.

interface Appel {
  callId: string;
  name: string;
  args: Record<string, unknown>;
  status: string;
  output: unknown;
}
interface Flux {
  messages: BaseMessage[];
  toolCalls: Appel[];
  isLoading: boolean;
  values: Record<string, unknown>;
  error: unknown;
}
const VIDE: Flux = { messages: [], toolCalls: [], isLoading: false, values: {}, error: undefined };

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
      interrupt: undefined,
      isThreadLoading: false,
      submit: faux.submit,
      stop: async () => {},
    }),
    useMessageMetadata: () => ({ optimisticStatus: faux.statut }),
  };
});
vi.mock("@/features/support/Support", () => ({
  Support: ({ fiche }: { fiche: { titre: string } }) => (
    <aside aria-label="Support">{fiche.titre}</aside>
  ),
}));

const submit = vi.fn<(entree: Record<string, unknown>) => Promise<void>>();
let lus: string[] = [];
let vignettes: VignetteLue[] = [];
/** Les tableaux que le projet relu connaît, et ce qui retient sa relecture. */
let fiches: FicheTableau[] | undefined;
let relecture: Promise<void> | null = null;

function changerFlux(champs: Partial<Flux>) {
  act(() => {
    faux.flux = { ...(faux.flux as Flux), ...champs };
    faux.abonnes.forEach((prevenir) => prevenir());
  });
}

const VENTES: TableauDuFil = { tableau: "ventes", version: 1, titre: "Suivi des ventes" };

/** Un tour dont l'agent a appelé ces outils, l'un après l'autre. */
function tour(noms: Record<string, string>): Pick<Flux, "messages" | "toolCalls"> {
  const appels = Object.entries(noms).map(([callId, name]) => ({
    callId,
    name,
    args: { titre: "Suivi des ventes" },
    status: "finished",
    output: "ok",
  }));
  return {
    messages: [
      new HumanMessage({ id: "h1", content: "Un tableau de bord des ventes" }),
      ...appels.flatMap(({ callId, name, args }) => [
        new AIMessage({ id: `m-${callId}`, content: "", tool_calls: [{ id: callId, name, args }] }),
        new ToolMessage({ tool_call_id: callId, content: "ok" }),
      ]),
      new AIMessage({ id: "fin", content: "Voilà." }),
    ],
    toolCalls: appels,
  };
}
const COMPOSE = {
  ...tour({ t1: "composer_tableau_de_bord" }),
  values: { tableaux_de_bord: { t1: VENTES } },
};

const panneau = () => screen.queryByRole("complementary", { name: "Tableau de bord" });
const saisie = () => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Message"]')!;
function envoyer(texte: string) {
  fireEvent.change(saisie(), { target: { value: texte } });
  fireEvent.click(screen.getByRole("button", { name: "Envoyer" }));
}

beforeEach(async () => {
  faux.flux = VIDE;
  faux.statut = undefined;
  submit.mockReset().mockResolvedValue(undefined);
  faux.submit = submit;
  lus = [];
  vignettes = [vignette("CA")];
  fiches = undefined;
  relecture = null;
  preparerDom({ dernierProjet: "ventes" });
  mesurer(1200);
  serveurFils();
  const fiche = { id: "ventes", nom: "Ventes", cree_le: "2026-11-01T09:00:00Z" };
  const vides = ["termes", "relations", "supports", "automatisations", "documents", "certifiees"];
  definirClient({
    runs: {
      wait: async (_fil, _assistant, charge) => {
        const demande = charge?.input as { action: string; tableau?: string };
        const reponses: Record<string, unknown> = {
          lister: [fiche],
          lister_agents: [],
          suggerer: [],
          ouvrir: {
            ...fiche,
            ...Object.fromEntries(vides.map((cle) => [cle, []])),
            sources: [{ table: "ventes", lignes: 10, colonnes: [], fichier: "ventes.csv" }],
            contrats: {},
            memoire: "",
            glossaire: "",
            marque: null,
            tableaux_de_bord: fiches,
          },
          lire_tableau_de_bord: { tableau_de_bord: tableau({ vignettes }) },
        };
        if (demande.action === "ouvrir" && relecture) await relecture;
        if (demande.action === "lire_tableau_de_bord") lus.push(demande.tableau ?? "");
        return { ok: true, erreur: null, resultat: reponses[demande.action] ?? null };
      },
    },
  });
  render(
    <TooltipProvider>
      <App />
    </TooltipProvider>,
  );
  await waitFor(() => expect(saisie()).toBeTruthy());
});
afterEach(() => {
  nettoyer();
  vi.unstubAllGlobals();
});

describe("ouverture depuis le fil", () => {
  // Bugs attrapés : il faut chercher le tableau qu'on vient de demander ; une fois fermé, son étape ne
  // le rouvre pas.
  it("s'ouvre dès qu'il est produit, et « Ouvrir » le rouvre", async () => {
    expect(panneau()).toBeNull();
    changerFlux(COMPOSE);
    await screen.findByRole("figure", { name: "CA" });
    expect(within(panneau()!).getByRole("heading", { level: 2 }).textContent).toBe(VENTES.titre);
    expect(lus).toEqual(["ventes"]);

    await userEvent.click(screen.getByRole("button", { name: "Fermer le tableau de bord" }));
    expect(panneau()).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "Ouvrir" }));
    expect(panneau()).not.toBeNull();
  });

  // Bug attrapé : « Ouvrir » sur une étape qui n'a produit aucun tableau, et qui n'ouvre rien.
  it("une étape sans référence n'a rien à ouvrir", async () => {
    changerFlux({ ...COMPOSE, values: {} });
    await screen.findByText("Tableau de bord : Suivi des ventes");
    expect(screen.queryByRole("button", { name: "Ouvrir" })).toBeNull();
  });

  // Bugs attrapés : support et tableau l'un sur l'autre ; un fil rouvert montre toujours le tableau,
  // même quand un support a été composé après lui.
  it.each([
    ["support", { t1: "composer_tableau_de_bord", s1: "composer_support" }],
    ["tableau", { s1: "composer_support", t1: "composer_tableau_de_bord" }],
  ])("à la réouverture d'un fil, seul le dernier produit s'ouvre : %s", async (attendu, noms) => {
    changerFlux({
      ...tour(noms),
      values: { artefacts: [BILAN], tableaux_de_bord: { t1: VENTES } },
    });
    await act(async () => {});
    const support = screen.queryByRole("complementary", { name: "Support" });
    expect([support !== null, panneau() !== null]).toEqual([
      attendu === "support",
      attendu === "tableau",
    ]);
  });
});

describe("messages envoyés", () => {
  // Bugs attrapés : l'agent ne sait pas quel tableau modifier ; ou il croit encore ouvert un tableau
  // fermé, l'état gardant le dernier reçu.
  it("portent le tableau affiché, ou `null` une fois fermé", async () => {
    changerFlux(COMPOSE);
    await screen.findByRole("figure", { name: "CA" });
    envoyer("Ajoute un onglet Clients");
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0]?.[0]).toMatchObject({ tableau_ouvert: "ventes" });

    await userEvent.click(screen.getByRole("button", { name: "Fermer le tableau de bord" }));
    envoyer("Et le total ?");
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
    expect(submit.mock.calls[1]?.[0]).toMatchObject({ tableau_ouvert: null });
  });

  // Bug attrapé : un tableau tout juste composé passe pour supprimé tant que le projet n'est pas relu :
  // il ne s'ouvre pas, ou l'agent ne sait pas qu'il est à l'écran.
  it("portent un tableau tout neuf avant même que le projet soit relu", async () => {
    fiches = [
      { ...VENTES, modifie_le: "2026-12-26T09:00:00+00:00", epingle: false, archive: false },
    ];
    changerFlux(COMPOSE);
    await screen.findByRole("figure", { name: "CA" });
    relecture = new Promise(() => {});
    const stocks: TableauDuFil = { tableau: "stocks", version: 1, titre: "Stocks du réseau" };
    changerFlux({
      isLoading: true,
      values: { tableaux_de_bord: { t1: VENTES, t2: stocks } },
    });

    expect(within(panneau()!).getByRole("heading", { level: 2 }).textContent).toBe(stocks.titre);
    changerFlux({ isLoading: false });
    envoyer("Ajoute un onglet Magasins");
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0]?.[0]).toMatchObject({ tableau_ouvert: "stocks" });
  });

  // Bug attrapé : « Réessayer » repart sans la clé, l'agent modifie un autre tableau.
  it("la portent aussi quand l'envoi est relancé", async () => {
    changerFlux(COMPOSE);
    await screen.findByRole("figure", { name: "CA" });
    envoyer("Ajoute un onglet Clients");
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    faux.statut = "failed";
    changerFlux({ error: new TypeError("Failed to fetch") });

    fireEvent.click(await screen.findByRole("button", { name: "Réessayer" }));

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
    expect(submit.mock.calls[1]?.[0]).toMatchObject({ tableau_ouvert: "ventes" });
  });
});

describe("message préparé pendant une modification", () => {
  // Bug attrapé : la demande entre dans l'ancien message en cours de modification ; l'envoyer efface la
  // suite de la conversation.
  it("« Demander la correction » laisse le texte en cours, et dit pourquoi", async () => {
    const demande = "Corrige la vignette « Rayons ».";
    vignettes = [
      vignette("Rayons", {
        etat: "erreur",
        graphique: null,
        erreur: { code: "colonne", texte: "La colonne a disparu.", demande },
      }),
    ];
    fireEvent.change(saisie(), { target: { value: "Mon brouillon" } });
    changerFlux(COMPOSE);
    const bouton = await screen.findByRole("button", { name: /^Demander la correction/ });
    await userEvent.click(screen.getByRole("button", { name: "Modifier ce message" }));
    const modifie = "Un tableau de bord des ventes, par ville";
    fireEvent.change(saisie(), { target: { value: modifie } });

    await userEvent.click(bouton);

    expect(saisie().value).toBe(modifie);
    expect(screen.getByText(/^Tu modifies un message : envoie ou annule/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^Annuler/ }));
    expect(saisie().value).toBe("Mon brouillon");
  });
});

describe("panneau agrandi", () => {
  // Bug attrapé : la conversation, couverte, se parcourt encore au clavier ; ou Échap ne la rend pas.
  it("met la conversation hors d'atteinte, puis la rend", async () => {
    changerFlux(COMPOSE);
    await screen.findByRole("figure", { name: "CA" });

    await userEvent.click(screen.getByRole("button", { name: "Agrandir" }));
    expect(saisie().closest("[inert]")).not.toBeNull();

    await userEvent.keyboard("{Escape}");
    expect(saisie().closest("[inert]")).toBeNull();
    expect(panneau()).not.toBeNull();
  });

  // Bug attrapé : dans une fenêtre étroite, où le panneau couvre déjà tout, un bouton sans effet.
  it("n'est pas proposé quand le panneau a déjà toute la fenêtre", async () => {
    changerFlux(COMPOSE);
    await screen.findByRole("figure", { name: "CA" });

    act(() => {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: 820 });
      window.dispatchEvent(new Event("resize"));
    });

    await waitFor(() => expect(screen.queryByRole("button", { name: "Agrandir" })).toBeNull());
    expect(panneau()).not.toBeNull();
  });

  // Bugs attrapés : la demande part toute seule ; elle efface le brouillon ; elle attend dans une
  // saisie que le panneau couvre.
  it("« Demander la correction » rend la conversation et prépare le message, sans l'envoyer", async () => {
    const demande = "Corrige la vignette « Rayons ».";
    vignettes = [
      vignette("Rayons", {
        etat: "erreur",
        graphique: null,
        erreur: { code: "colonne", texte: "La colonne a disparu.", demande },
      }),
    ];
    fireEvent.change(saisie(), { target: { value: "Mon brouillon" } });
    changerFlux(COMPOSE);
    const bouton = await screen.findByRole("button", { name: /^Demander la correction/ });
    await userEvent.click(screen.getByRole("button", { name: "Agrandir" }));

    await userEvent.click(bouton);

    expect(saisie().value).toBe(`${demande}\n\nMon brouillon`);
    await waitFor(() => expect(document.activeElement).toBe(saisie()));
    expect(saisie().closest("[inert]")).toBeNull();
    expect(submit).not.toHaveBeenCalled();
  });
});
