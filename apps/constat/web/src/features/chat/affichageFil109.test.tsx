// @vitest-environment jsdom
import { act, render, screen, waitFor, within } from "@testing-library/react";
import { AIMessage, HumanMessage, ToolMessage, type BaseMessage } from "@langchain/core/messages";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { nettoyer, preparerDom, serveurFils } from "@/features/projets/harnaisBarre";
import * as projets from "@/lib/projets";
import { Chat } from "./Chat";
import type { AffichageDuFil } from "./types";

// Spec 109 : la carte d'un affichage à sa place dans la conversation. Le flux et le graphe
// `projet` sont faux ; le dessin est remplacé par un compteur de rendus.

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

const faux = vi.hoisted(() => ({
  flux: null as unknown,
  abonnes: new Set<() => void>(),
  dessins: [] as string[],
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
      submit: async () => {},
      stop: async () => {},
    }),
    useMessageMetadata: () => ({ optimisticStatus: undefined }),
  };
});
vi.mock("@/features/visionneuse/composants/Graphique", () => ({
  Graphique: ({ graphique }: { graphique: { analyse: string } }) => {
    faux.dessins.push(graphique.analyse);
    return <p>dessin de {graphique.analyse}</p>;
  },
}));

function changerFlux(champs: Partial<Flux>) {
  act(() => {
    faux.flux = { ...(faux.flux as Flux), ...champs };
    faux.abonnes.forEach((prevenir) => prevenir());
  });
}

const outil = (callId: string, name: string, args: Record<string, unknown>): Appel => ({
  callId,
  name,
  args,
  status: "finished",
  output: "ok",
});
const REQUETES = [
  outil("r1", "interroger", { id: "ca-par-mois", description: "CA par mois", sql: "SELECT 1" }),
  outil("r2", "interroger", { id: "ca-par-ville", description: "CA par ville", sql: "SELECT 2" }),
];
const MOIS = outil("a1", "afficher", { analyse: "ca-par-mois" });
const VILLE = outil("a2", "afficher", { analyse: "ca-par-ville" });
const REFUSE: Appel = {
  ...outil("a0", "afficher", { analyse: "ca-par-jour" }),
  status: "error",
  output: { status: "error", content: "Refusé : analyse périmée." },
};
const reference = (analyse: string): AffichageDuFil => ({
  affichage: `${analyse}-0123456789ab`,
  analyse,
  forme: "courbe",
  lignes: 12,
});
const AFFICHAGES = { a1: reference("ca-par-mois"), a2: reference("ca-par-ville") };

/** Un message de l'agent par groupe d'appels, puis sa réponse. */
function tour(groupes: Appel[][], reponse = ""): Pick<Flux, "messages" | "toolCalls"> {
  const messages: BaseMessage[] = [
    new HumanMessage({ id: "h1", content: "Comment évolue le CA ?" }),
  ];
  groupes.forEach((appels, rang) => {
    messages.push(
      new AIMessage({
        id: `m${rang}`,
        content: "",
        tool_calls: appels.map((a) => ({ id: a.callId, name: a.name, args: a.args })),
      }),
      ...appels.map((a) => new ToolMessage({ tool_call_id: a.callId, content: "ok" })),
    );
  });
  if (reponse) messages.push(new AIMessage({ id: "fin", content: reponse }));
  return { messages, toolCalls: groupes.flat() };
}

async function ouvrir(flux: Partial<Flux>) {
  faux.flux = {
    messages: [],
    toolCalls: [],
    isLoading: false,
    values: {},
    error: undefined,
    ...flux,
  };
  const rien = () => {};
  render(
    <TooltipProvider>
      <Chat
        projet="ventes"
        threadId="fil"
        onCree={rien}
        onArtefact={rien}
        onOuvrirSupport={rien}
        onNouvelleConversation={rien}
        onMemoire={rien}
      />
    </TooltipProvider>,
  );
  await act(async () => {});
}

let illisibles: string[] = [];

beforeEach(() => {
  faux.dessins.length = 0;
  illisibles = [];
  preparerDom();
  serveurFils();
  vi.stubGlobal(
    "ResizeObserver",
    class {
      constructor(private rappel: ResizeObserverCallback) {}
      observe(cible: Element) {
        const entree = { target: cible, contentRect: { width: 616, height: 0 } };
        this.rappel([entree as ResizeObserverEntry], this as unknown as ResizeObserver);
      }
      unobserve() {}
      disconnect() {}
    },
  );
  projets.definirClient({
    runs: {
      wait: async (_fil, _assistant, charge) => {
        const { action, affichage = "" } = charge?.input as { action: string; affichage?: string };
        if (action !== "lire_affichage") {
          return { ok: true, erreur: null, resultat: action === "lister_agents" ? [] : null };
        }
        const analyse = affichage.slice(0, -13);
        if (illisibles.includes(analyse)) {
          return { ok: false, erreur: "Affichage illisible.", resultat: null };
        }
        const graphique = { analyse, composition: "courbe", candidates: ["courbe"], donnees: {} };
        const lu = { id: affichage, analyse, libelle: analyse, graphique, polarite: null };
        return {
          ok: true,
          erreur: null,
          resultat: { affichage: { ...lu, colonnes: ["mois"], lignes: [["2026-01"]] } },
        };
      },
    },
  });
});
afterEach(() => {
  nettoyer();
  vi.unstubAllGlobals();
});

const cartes = () => screen.getAllByRole("figure").map((c) => c.getAttribute("aria-label"));
const etapes = () => screen.queryAllByRole("list", { name: "Étapes de l'agent" });

describe("affichages dans la conversation (spec 109)", () => {
  // Bugs attrapés : la carte se replie avec les étapes, ou part au premier message du tour ; elle
  // est comptée une seconde fois dans le résumé.
  it("reste visible, dans l'ordre, quand les étapes se replient", async () => {
    const values = { affichages: AFFICHAGES };
    await ouvrir({ ...tour([REQUETES, [MOIS, VILLE]]), isLoading: true, values });
    expect(cartes()).toEqual(["ca-par-mois", "ca-par-ville"]);

    changerFlux({ ...tour([REQUETES, [MOIS, VILLE]], "Le CA progresse."), isLoading: false });

    // La fin d'un tour n'est retenue qu'après un court délai (`useTourStable`).
    expect(await screen.findByRole("button", { name: "2 requêtes" })).toBeTruthy();
    expect(etapes()).toHaveLength(1);
    expect(cartes()).toEqual(["ca-par-mois", "ca-par-ville"]);
    const reponse = screen.getByText("Le CA progresse.");
    const derniere = screen.getAllByRole("figure")[1] as HTMLElement;
    expect(
      derniere.compareDocumentPosition(reponse) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  // Bug attrapé : un appel réussi laisse un cadre d'étapes vide, ou disparaît sans sa carte.
  it("montre l'appel en étape tant que sa carte n'existe pas", async () => {
    const enCours = { ...MOIS, status: "running", output: null };
    await ouvrir({ ...tour([[enCours]]), isLoading: true });
    expect(within(etapes()[0] as HTMLElement).getByText("Affichage : ca-par-mois")).toBeTruthy();
    expect(screen.queryByRole("figure")).toBeNull();

    changerFlux({ ...tour([[MOIS]]), values: { affichages: { a1: AFFICHAGES.a1 } } });

    expect(cartes()).toEqual(["ca-par-mois"]);
    expect(etapes()).toHaveLength(0);
  });

  // Bug attrapé : la carte retirée des étapes, un refus corrigé redevient une erreur sans suite.
  it("replie un refus que l'agent a corrigé par un affichage", async () => {
    await ouvrir({
      ...tour([[REFUSE], [MOIS]], "Voici."),
      values: { affichages: { a1: AFFICHAGES.a1 } },
    });

    expect(screen.getByText("Affichage : ca-par-jour")).toBeTruthy();
    expect(screen.getByText("corrigé ensuite")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Réessayer" })).toBeNull();
  });

  // Bug attrapé : un affichage illisible emporte les autres messages.
  it("garde la conversation quand un affichage est illisible", async () => {
    illisibles = ["ca-par-mois"];
    await ouvrir({
      ...tour([[MOIS, VILLE]], "Le CA progresse."),
      values: { affichages: AFFICHAGES },
    });

    const [mois, ville] = screen.getAllByRole("figure") as [HTMLElement, HTMLElement];
    expect((await within(mois).findByRole("alert")).textContent).toContain("Affichage illisible.");
    expect(await within(ville).findByText("dessin de ca-par-ville")).toBeTruthy();
    expect(screen.getByText("Le CA progresse.")).toBeTruthy();
  });

  // Bug attrapé : chaque morceau de la réponse redessine tous les graphiques du fil.
  it("ne redessine pas la carte pendant que la réponse s'écrit", async () => {
    await ouvrir({ ...tour([[MOIS]]), isLoading: true, values: { affichages: AFFICHAGES } });
    await waitFor(() => expect(faux.dessins.length).toBeGreaterThan(0));
    const avant = faux.dessins.length;

    for (const texte of ["Le CA", "Le CA progresse", "Le CA progresse."]) {
      const affichages = structuredClone(AFFICHAGES);
      changerFlux({ ...tour([[MOIS]], texte), values: { affichages } });
    }

    expect(faux.dessins).toHaveLength(avant);
  });
});
