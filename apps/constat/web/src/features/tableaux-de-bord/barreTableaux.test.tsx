// @vitest-environment jsdom
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/App";
import { TooltipProvider } from "@/components/ui/tooltip";
import {
  attendreLigne,
  boutonMenu,
  ligne,
  nettoyer,
  preparerDom,
  serveurFils,
} from "@/features/projets/harnaisBarre";
import type { FicheTableau } from "@/lib/projets";
import { CATALOGUE_DEMO } from "./galerie/catalogue";
import { agentParAction, mesurer, tableau, type Entree } from "./harnaisTableaux";

// Spec 112, « Ranger » : les tableaux de bord dans la barre, la palette et le passage d'une zone à
// l'autre ; et le catalogue jusqu'à la saisie. L'app entière est montée ; seuls les serveurs et le flux
// sont faux.

const { submit, etatDuFil } = vi.hoisted(() => ({
  submit: vi.fn(),
  // Ce que le fil rouvert rend de son état.
  etatDuFil: { values: {} as Record<string, unknown> },
}));
vi.mock("@langchain/react", async (original) => ({
  ...(await original<Record<string, unknown>>()),
  useStream: () => ({
    messages: [],
    toolCalls: [],
    isLoading: false,
    values: etatDuFil.values,
    error: undefined,
    interrupt: undefined,
    isThreadLoading: false,
    submit,
    stop: async () => {},
  }),
  useMessageMetadata: () => ({}),
}));

const fiche = (id: string, titre: string): FicheTableau => ({
  tableau: id,
  titre,
  version: 1,
  modifie_le: "2026-12-26T09:00:00+00:00",
  epingle: false,
  archive: false,
});
let tableaux: FicheTableau[] = [];
let recues: Entree[] = [];
/** Le tour de l'agent qui retient une suppression dans la file ; rejetée, l'agent refuse. */
let tour: Promise<void> | null = null;

const envoyees = (action: string) => recues.filter((e) => e.action === action);
const panneau = () => screen.queryByRole("complementary", { name: "Tableau de bord" });
const saisie = () => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Message"]')!;
const GROUPE = /^Tableaux de bord/;

beforeEach(async () => {
  submit.mockReset();
  tour = null;
  etatDuFil.values = {};
  tableaux = [fiche("tb-1", "Suivi des ventes"), fiche("tb-2", "Stocks du réseau")];
  preparerDom({ dernierProjet: "ventes" });
  mesurer(1200);
  serveurFils();
  const projet = { id: "ventes", nom: "Ventes", cree_le: "2026-11-01T09:00:00Z" };
  const vides = ["termes", "relations", "supports", "automatisations", "documents", "certifiees"];
  recues = agentParAction({
    lister: () => [projet],
    lister_agents: () => [],
    lister_skills: () => [],
    suggerer: () => [],
    ouvrir: () => ({
      ...projet,
      ...Object.fromEntries(vides.map((cle) => [cle, []])),
      sources: [{ table: "ventes", lignes: 10, colonnes: [], fichier: "ventes.csv" }],
      contrats: {},
      memoire: "",
      glossaire: "",
      marque: null,
      tableaux_de_bord: tableaux,
    }),
    lire_trames: () => CATALOGUE_DEMO,
    lire_tableau_de_bord: () => ({ tableau_de_bord: tableau() }),
    etat_tableau_de_bord: ({ tableau: id, projet: _projet, action: _action, ...etat }) => {
      tableaux = tableaux.map((t) => (t.tableau === id ? { ...t, ...etat } : t));
    },
    supprimer_tableau_de_bord: async ({ tableau: id }) => {
      if (tour) await tour;
      tableaux = tableaux.filter((t) => t.tableau !== id);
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
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function ouvrirDepuisLaBarre(titre: string) {
  await userEvent.click(await attendreLigne(titre, GROUPE));
  await screen.findByRole("figure", { name: "CA" });
}
async function gesteDeLigne(titre: string, action: RegExp) {
  await userEvent.click(boutonMenu(await attendreLigne(titre, GROUPE)));
  const menu = await screen.findByRole("menu");
  await userEvent.click(within(menu).getByRole("menuitem", { name: action }));
}

describe("ranger un tableau de bord", () => {
  // Bugs attrapés : le titre part vers `etat_support` ; le panneau ouvert garde l'ancien.
  it("renommer change la ligne et le panneau ouvert", async () => {
    await ouvrirDepuisLaBarre("Suivi des ventes");
    await gesteDeLigne("Suivi des ventes", /^Renommer/);
    const champ = await screen.findByRole("textbox", { name: "Nouveau titre du tableau de bord" });
    await userEvent.clear(champ);
    await userEvent.type(champ, "Ventes du réseau{Enter}");

    await waitFor(() => expect(ligne("Ventes du réseau")).toBeDefined());
    expect(envoyees("etat_tableau_de_bord")).toEqual([
      expect.objectContaining({ projet: "ventes", tableau: "tb-1", titre: "Ventes du réseau" }),
    ]);
    expect(within(panneau()!).getByRole("heading", { level: 2 }).textContent).toBe(
      "Ventes du réseau",
    );
  });

  // Bugs attrapés : archivé, le tableau reste ouvert, ou il n'est plus atteignable ; archiver un autre
  // ferme celui qu'on lit.
  it("archiver ferme son panneau, et lui seul ; « Annuler » le rend", async () => {
    await ouvrirDepuisLaBarre("Suivi des ventes");
    await gesteDeLigne("Stocks du réseau", /^Archiver/);
    await waitFor(() => expect(ligne("Stocks du réseau")).toBeUndefined());
    expect(panneau()).not.toBeNull();

    await gesteDeLigne("Suivi des ventes", /^Archiver/);
    await waitFor(() => expect(panneau()).toBeNull());
    expect(ligne("Suivi des ventes")).toBeUndefined();

    await userEvent.click(await screen.findByRole("button", { name: /^Annuler/ }));
    await waitFor(() => expect(ligne("Suivi des ventes")).toBeDefined());
    expect(envoyees("etat_tableau_de_bord").at(-1)).toMatchObject({
      tableau: "tb-1",
      archive: false,
    });
  });

  // Bugs attrapés : supprimé sans confirmation ; le panneau reste sur un tableau parti à la corbeille.
  it("supprimer demande confirmation, puis ferme son panneau", async () => {
    await ouvrirDepuisLaBarre("Suivi des ventes");
    await gesteDeLigne("Suivi des ventes", /^Supprimer/);
    const boite = await screen.findByRole("alertdialog");
    expect(envoyees("supprimer_tableau_de_bord")).toEqual([]);

    await userEvent.click(within(boite).getByRole("button", { name: "Supprimer" }));

    await waitFor(() => expect(panneau()).toBeNull());
    expect(envoyees("supprimer_tableau_de_bord")).toEqual([
      expect.objectContaining({ projet: "ventes", tableau: "tb-1" }),
    ]);
    await waitFor(() => expect(ligne("Suivi des ventes")).toBeUndefined());
    expect(ligne("Stocks du réseau")).toBeDefined();
  });

  // Bugs attrapés : pendant un tour, la ligne reste comme si de rien n'était, et se supprime ou se renomme
  // encore ; replier la barre fait oublier l'attente ; un refus laisse la ligne morte.
  it("une suppression en attente se voit sur la ligne, sans aucun geste, jusqu'au refus", async () => {
    let refuser: (e: Error) => void = () => {};
    tour = new Promise((_, r) => (refuser = r));
    await gesteDeLigne("Suivi des ventes", /^Supprimer/);
    const boite = await screen.findByRole("alertdialog");
    await userEvent.click(within(boite).getByRole("button", { name: "Supprimer" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());

    const sansGeste = async () => {
      const suspendue = await attendreLigne("Suivi des ventes", GROUPE);
      expect(suspendue.textContent).toContain("Suppression…");
      expect(suspendue.getAttribute("aria-disabled")).toBe("true");
      act(() => suspendue.focus());
      await userEvent.keyboard("{Enter}{F2}{Shift>}{F10}{/Shift}");
      act(() => boutonMenu(suspendue).focus());
      await userEvent.keyboard("{Enter}");
      fireEvent.contextMenu(suspendue);
      expect(panneau()).toBeNull();
      expect(screen.queryByRole("textbox", { name: /^Nouveau titre/ })).toBeNull();
      expect(screen.queryByRole("menu")).toBeNull();
    };
    await sansGeste();
    const basculerLaBarre = () => userEvent.keyboard("{Meta>}\\{/Meta}{Control>}\\{/Control}");
    await basculerLaBarre();
    expect(ligne("Suivi des ventes")).toBeUndefined();
    await basculerLaBarre();
    await sansGeste();
    expect(ligne("Stocks du réseau")?.getAttribute("aria-disabled")).toBeNull();

    await act(async () => refuser(new Error("Suppression refusée.")));
    await waitFor(() => expect(ligne("Suivi des ventes")?.textContent).toContain("v1"));
    await ouvrirDepuisLaBarre("Suivi des ventes");
    expect(envoyees("supprimer_tableau_de_bord")).toHaveLength(1);
  });
});

describe("retrouver un tableau de bord", () => {
  // Bug attrapé : la palette connaît les supports et ignore les tableaux de bord.
  it("la palette le trouve et l'ouvre", async () => {
    await userEvent.keyboard("{Meta>}k{/Meta}{Control>}k{/Control}");
    await userEvent.type(await screen.findByRole("combobox", { name: /^Rechercher/ }), "stocks");
    const option = await screen.findByRole("option", { name: /Stocks du réseau/ });
    expect(option.textContent).toContain("Tableau de bord");
    await userEvent.keyboard("{Enter}");

    await waitFor(() => expect(panneau()).not.toBeNull());
    expect(envoyees("lire_tableau_de_bord").at(-1)).toMatchObject({ tableau: "tb-2" });
  });

  // Bugs attrapés : F6 saute le panneau ; agrandi, F6 annonce une zone couverte, où le focus ne va pas.
  it("F6 passe par son panneau, et n'en sort pas quand il couvre tout", async () => {
    // jsdom ne dessine rien : sans boîte, aucun contrôle ne passerait pour visible.
    vi.spyOn(Element.prototype, "getClientRects").mockReturnValue([{}] as unknown as DOMRectList);
    await ouvrirDepuisLaBarre("Suivi des ventes");
    act(() => saisie().focus());

    await userEvent.keyboard("{F6}");
    expect(panneau()!.contains(document.activeElement)).toBe(true);
    expect(screen.getAllByRole("status").map((s) => s.textContent)).toContain("Tableau de bord");
    await userEvent.keyboard("{F6}");
    expect(panneau()!.contains(document.activeElement)).toBe(false);

    await userEvent.click(screen.getByRole("button", { name: "Agrandir" }));
    await userEvent.keyboard("{F6}");
    expect(panneau()!.contains(document.activeElement)).toBe(true);
  });
});

describe("rouvrir la conversation d'un tableau de bord", () => {
  async function rouvrir(tableau: string) {
    etatDuFil.values = {
      tableaux_de_bord: { t1: { tableau, version: 1, titre: "Suivi des ventes" } },
    };
    await userEvent.click(await screen.findByRole("button", { name: /^CA par ville/ }));
    await waitFor(() => expect(envoyees("ouvrir").length).toBeGreaterThan(1));
    await act(async () => {});
  }

  // Bugs attrapés : un tableau supprimé rouvre un panneau en erreur à chaque retour dans sa conversation ;
  // l'agent reçoit l'id d'un tableau qui n'existe plus.
  it("supprimé, il ne s'ouvre pas et ne part pas avec le message", async () => {
    await rouvrir("tb-supprime");
    expect(panneau()).toBeNull();

    fireEvent.change(saisie(), { target: { value: "Et le total ?" } });
    fireEvent.click(screen.getByRole("button", { name: "Envoyer" }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0]?.[0]).toMatchObject({ tableau_ouvert: null });
  });

  // Bug attrapé : archivé, il passe pour supprimé.
  it("archivé, il s'ouvre et part avec le message", async () => {
    tableaux = [{ ...fiche("tb-1", "Suivi des ventes"), archive: true }];
    await rouvrir("tb-1");
    await screen.findByRole("figure", { name: "CA" });

    fireEvent.change(saisie(), { target: { value: "Ajoute un onglet" } });
    fireEvent.click(screen.getByRole("button", { name: "Envoyer" }));
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0]?.[0]).toMatchObject({ tableau_ouvert: "tb-1" });
  });
});

describe("choisir une trame", () => {
  async function choisirTrame(nom: string) {
    await userEvent.click(await screen.findByRole("button", { name: "Nouveau tableau de bord" }));
    await userEvent.click(await screen.findByRole("button", { name: nom }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  }

  // Bugs attrapés : la demande part toute seule ; elle efface le brouillon ; la fenêtre rend le focus à
  // la barre ; changer d'avis laisse les deux trames dans le message.
  it("prépare le message dans la saisie, sans l'envoyer, et la dernière choisie l'emporte", async () => {
    fireEvent.change(saisie(), { target: { value: "Par ville, et par mois." } });

    await choisirTrame("Suivi mensuel");
    expect(saisie().value).toBe(
      "Crée un tableau de bord avec la trame Suivi mensuel.\n\nPar ville, et par mois.",
    );
    await waitFor(() => expect(document.activeElement).toBe(saisie()));

    await choisirTrame("Clients");
    expect(saisie().value).toBe(
      "Crée un tableau de bord avec la trame Clients.\n\nPar ville, et par mois.",
    );
    expect(submit).not.toHaveBeenCalled();
  });

  // Bug attrapé : dans une fenêtre étroite, le message attend sous la barre et le tableau qui couvrent
  // la saisie.
  it("découvre la saisie dans une fenêtre étroite", async () => {
    await ouvrirDepuisLaBarre("Suivi des ventes");
    act(() => {
      Object.defineProperty(window, "innerWidth", { configurable: true, value: 700 });
      window.dispatchEvent(new Event("resize"));
    });
    await userEvent.click(await screen.findByRole("button", { name: "Ouvrir la barre du projet" }));

    await choisirTrame("Clients");

    await waitFor(() => expect(document.activeElement).toBe(saisie()));
    expect(document.querySelector("[data-barre-superposee]")).toBeNull();
    expect(panneau()).toBeNull();
    expect(saisie().value).toContain("Clients");
  });
});
