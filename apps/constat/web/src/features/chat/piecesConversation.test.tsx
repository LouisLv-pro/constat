// @vitest-environment jsdom
import {
  act,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { HumanMessage, type BaseMessage } from "@langchain/core/messages";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import { nettoyer, preparerDom, serveurFils } from "@/features/projets/harnaisBarre";
import * as projets from "@/lib/projets";

// Spec 91, pièces jointes, éprouvées sur l'app entière : lâcher, puces, envoi, file, modification.
// Seuls le réseau est faux : le flux (`useStream`), le graphe `projet` (`definirClient`) et les
// fils. Les panneaux étrangers au sujet (support, paramètres, palette) sont vides.
//
// Formes fixées par l'agent principal : `PieceJointe = { nature, id, nom }` ; le message part avec
// `new HumanMessage({ content, additional_kwargs: { pieces } })`.
//
// Libellés et choix fixés par ces tests (la spec ne les nomme pas) :
// - le trombone est un bouton dont le nom commence par « Joindre » ;
// - une puce est un élément de liste (`li`) ; son bouton de retrait se nomme « Retirer <nom> » ;
// - pour un classeur, la puce porte un bouton par feuille ; en choisir une fait partir le message
//   qui attendait, sans second clic sur « Envoyer » ;
// - une extension inconnue ne bloque pas l'envoi des autres pièces : elle est laissée de côté. Un
//   refus du serveur, lui, retient tout le message ;
// - l'`id` d'une référence est la table (source) ou l'identifiant (document) rendu par le dépôt.

interface PieceJointe {
  nature: "source" | "document";
  id: string;
  nom: string;
}
interface Flux {
  messages: BaseMessage[];
  isLoading: boolean;
  values: Record<string, unknown>;
  error: unknown;
}
type Entree = Record<string, unknown> & { action: string };

const faux = vi.hoisted(() => ({
  flux: null as unknown,
  abonnes: new Set<() => void>(),
  submit: null as unknown,
  /** Sort du dernier envoi : « failed » quand l'agent ne l'a jamais reçu. */
  statut: undefined as "failed" | undefined,
}));

vi.mock("@langchain/react", async (original) => {
  const { useSyncExternalStore } = await import("react");
  return {
    ...(await original<Record<string, unknown>>()),
    useStream: () => {
      const flux = useSyncExternalStore(
        (surChangement) => {
          faux.abonnes.add(surChangement);
          return () => faux.abonnes.delete(surChangement);
        },
        () => faux.flux as Flux,
      );
      return {
        ...flux,
        toolCalls: [],
        interrupt: undefined,
        isThreadLoading: false,
        submit: faux.submit,
        stop: async () => {},
      };
    },
    useMessageMetadata: () => ({ optimisticStatus: faux.statut }),
  };
});
vi.mock("@/features/support/Support", () => ({ Support: () => null }));
vi.mock("@/features/parametres/Parametres", () => ({ Parametres: () => null }));
vi.mock("@/features/palette/PilotagePalette", () => ({ PilotagePalette: () => null }));

/** Change l'état du flux et rend l'app. */
function changerFlux(champs: Partial<Flux>) {
  act(() => {
    faux.flux = { ...(faux.flux as Flux), ...champs };
    faux.abonnes.forEach((prevenir) => prevenir());
  });
}

interface MessageParti {
  texte: string;
  pieces: PieceJointe[];
}
type Envoi = [
  entree: { messages?: HumanMessage[] } & Record<string, unknown>,
  options: { forkFrom?: string },
];
const submit = vi.fn<(...envoi: Envoi) => Promise<void>>();

/** Les messages remis au flux, dans l'ordre. */
function partis(): MessageParti[] {
  return submit.mock.calls.flatMap(([entree]) =>
    (entree.messages ?? []).map((m) => ({
      texte: m.text,
      pieces: (m.additional_kwargs?.pieces ?? []) as PieceJointe[],
    })),
  );
}

// --- Faux graphe `projet` -------------------------------------------------------------------------

const TABLES: Record<string, string> = {
  "ventes.csv": "ventes",
  "Ventes 2026.csv": "ventes_2026",
  "stocks.csv": "stocks",
};
const FEUILLES = [
  { nom: "Janvier", lignes: 10, colonnes: 3 },
  { nom: "Février", lignes: 12, colonnes: 3 },
];
const FICHE = { id: "ventes", nom: "Ventes", cree_le: "2026-11-01T09:00:00Z", nb_supports: 0 };

let appels: Entree[] = [];
/** Raison du refus du serveur, par nom de fichier. */
let refus: Record<string, string> = {};
/** Sources liées à un fichier du poste (spec 90), rendues à la prochaine lecture du projet. */
let liens: Record<string, { chemin_fichier: string }> = {};

function profil(table: string, fichier: string) {
  const compte_rendu = {
    derive: { etat: "faite", constats: [] },
    qualite: { etat: "faite", resultats: [], retires: [] },
  };
  return { table, fichier, lignes: 9, colonnes: [], avertissements: [], compte_rendu };
}

function prevoir(nom: string) {
  if (/\.(csv|tsv|xlsx|parquet)$/i.test(nom)) {
    const table = TABLES[nom] ?? nom.replace(/\.\w+$/, "").toLowerCase();
    return { destination: "source", table, remplace: table === "ventes" };
  }
  const document = /\.(md|txt|pdf|pptx|docx)$/i.test(nom);
  return { destination: document ? "document" : "refuse", table: null, remplace: false };
}

function repondre(entree: Entree): unknown {
  const nom = String(entree.nom_fichier ?? "");
  switch (entree.action) {
    case "lister":
      return [FICHE];
    case "ouvrir":
      return {
        ...FICHE,
        sources: [profil("ventes", "ventes.csv")],
        contrats: {},
        termes: [],
        relations: [],
        glossaire: "",
        memoire: "",
        marque: null,
        supports: [],
        automatisations: [],
        documents: [],
        liens,
      };
    case "actualiser_sources":
      return [];
    case "prevoir_depot":
      return prevoir(nom);
    case "ajouter_source": {
      if (nom.endsWith(".xlsx") && !entree.feuille) {
        return { etat: "feuille_a_choisir", feuilles: FEUILLES };
      }
      const feuille = entree.feuille === "Février" ? "_fevrier" : "";
      return profil(`${prevoir(nom).table}${feuille}`, nom);
    }
    case "ajouter_document":
      return { id: "note-q1", titre: "Note Q1", type: "pdf", etiquettes: [], tables: [] };
    case "lister_agents":
    case "lister_skills":
    case "suggerer":
    case "diagnostiquer":
      return [];
    default:
      return null;
  }
}

const wait = vi.fn(async (_fil: null, _assistant: string, charge?: { input?: unknown }) => {
  const entree = charge?.input as Entree;
  appels.push(entree);
  const raison = entree.action.startsWith("ajouter_") ? refus[String(entree.nom_fichier)] : null;
  if (raison) return { ok: false, erreur: raison, resultat: null };
  return { ok: true, erreur: null, resultat: repondre(entree) };
});

/** Les dépôts demandés au serveur : `action nom_fichier`, suivi de la feuille s'il y en a une. */
function depots(): string[] {
  return appels
    .filter((a) => a.action.startsWith("ajouter_"))
    .map((a) => [a.action, a.nom_fichier, a.feuille].filter(Boolean).join(" "));
}

// --- Gestes ---------------------------------------------------------------------------------------

const fichier = (nom: string) => new File(["ville,ca\nParis,420\n"], nom);

function transfert(fichiers: File[]) {
  return {
    types: ["Files"],
    files: fichiers,
    items: fichiers.map((f) => ({ kind: "file", type: f.type, getAsFile: () => f })),
    getData: () => "",
  };
}

function lacher(...noms: string[]) {
  fireEvent.drop(window, { dataTransfer: transfert(noms.map(fichier)) });
}

const champ = () => screen.getByRole<HTMLTextAreaElement>("combobox", { name: "Message" });
const formulaire = () => champ().closest("form")!;
const ecrire = (texte: string) => fireEvent.change(champ(), { target: { value: texte } });
const boutonEnvoyer = () =>
  within(formulaire()).getByRole<HTMLButtonElement>("button", { name: "Envoyer" });
const envoyer = () => fireEvent.click(boutonEnvoyer());

const boutonsRetirer = () =>
  within(formulaire()).queryAllByRole("button", { name: /^Retirer .+\.\w+$/ });

/** La puce d'un fichier, au-dessus du champ. */
async function puce(nom: string): Promise<HTMLElement> {
  const retirer = await within(formulaire()).findByRole("button", { name: `Retirer ${nom}` });
  const element = retirer.closest("li");
  if (!element) throw new Error(`La puce de ${nom} n'est pas dans une liste.`);
  return element;
}

/** Attend que la puce dise `motif` : la prévision et le dépôt répondent après son apparition. */
async function attendrePuce(nom: string, motif: RegExp | string) {
  await waitFor(() => {
    const [retirer] = within(formulaire()).queryAllByRole("button", { name: `Retirer ${nom}` });
    expect(retirer?.closest("li")?.textContent ?? `(pas de puce ${nom})`).toMatch(motif);
  });
}

/** Laisse aboutir ce qui pourrait encore partir, avant d'affirmer que rien n'est parti. */
const laisserPasser = () => act(() => new Promise((resolve) => setTimeout(resolve, 30)));

beforeEach(async () => {
  appels = [];
  refus = {};
  liens = {};
  submit.mockReset().mockResolvedValue(undefined);
  wait.mockClear();
  faux.submit = submit;
  faux.statut = undefined;
  faux.flux = { messages: [], isLoading: false, values: {}, error: undefined };
  preparerDom({ dernierProjet: "ventes" });
  serveurFils();
  projets.definirClient({ runs: { wait } });
  const { default: App } = await import("@/App");
  render(
    <TooltipProvider>
      <App />
    </TooltipProvider>,
  );
  await screen.findByRole("combobox", { name: "Message" });
});

afterEach(nettoyer);

describe("témoin", () => {
  // Vert avant la spec 91 : prouve que les échecs des autres tests ne viennent pas du harnais.
  it("un message sans pièce part tel quel", async () => {
    ecrire("CA par ville ?");
    envoyer();

    await waitFor(() => expect(partis()).toEqual([{ texte: "CA par ville ?", pieces: [] }]));
    expect(depots()).toEqual([]);
  });
});

describe("joindre", () => {
  // Bug attrapé : le fichier lâché est encore déposé tout de suite, ou la puce ne dit pas où il ira.
  it("un fichier lâché dans un projet devient une puce, et rien n'est déposé avant l'envoi", async () => {
    lacher("stocks.csv", "Note Q1.pdf");

    await attendrePuce("stocks.csv", /source/i);
    await attendrePuce("Note Q1.pdf", /document/i);
    await laisserPasser();
    expect(depots()).toEqual([]);
    expect(submit).not.toHaveBeenCalled();
  });

  // Bug attrapé : le remplacement d'une source existante n'est annoncé qu'une fois fait.
  it("la puce dit qu'elle remplace une source du même nom", async () => {
    lacher("ventes.csv", "stocks.csv");

    await attendrePuce("ventes.csv", "remplace la source ventes");
    expect((await puce("stocks.csv")).textContent).not.toContain("remplace");
  });

  // Bug attrapé : la source liée (spec 90) perd son lien au dépôt sans que rien ne le dise.
  it("la puce dit qu'elle retire le lien d'une source liée, pas d'une source ordinaire", async () => {
    lacher("ventes.csv");
    await attendrePuce("ventes.csv", "remplace la source ventes");
    expect((await puce("ventes.csv")).textContent).not.toContain("lien");
    // Le dépôt fait relire le projet, où la source est maintenant liée.
    liens = { ventes: { chemin_fichier: "/Users/moi/exports/ventes.csv" } };
    envoyer();
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));

    lacher("ventes.csv");

    await attendrePuce("ventes.csv", "son lien avec le fichier du poste sera retiré");
  });

  // Bug attrapé : la puce retirée disparaît de l'écran mais son fichier est déposé à l'envoi.
  it("une puce retirée n'est ni déposée ni jointe", async () => {
    lacher("stocks.csv", "Note Q1.pdf");
    fireEvent.click(
      within(await puce("stocks.csv")).getByRole("button", { name: "Retirer stocks.csv" }),
    );
    ecrire("Résume");
    envoyer();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(depots()).toEqual(["ajouter_document Note Q1.pdf"]);
    expect(partis()[0]?.pieces.map((p) => p.nom)).toEqual(["Note Q1.pdf"]);
  });

  // Bug attrapé : le `.zip` est envoyé au serveur, disparaît sans un mot, ou bloque les autres.
  it("une extension inconnue porte son refus et n'est pas envoyée", async () => {
    lacher("archive.zip", "stocks.csv");
    await attendrePuce("archive.zip", /non pris en charge/i);
    await puce("stocks.csv");
    ecrire("Regarde");
    envoyer();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(depots()).toEqual(["ajouter_source stocks.csv"]);
    expect(partis()[0]?.pieces.map((p) => p.nom)).toEqual(["stocks.csv"]);
  });

  // Bug attrapé : un dossier entier lâché donne vingt puces, ou le plafond ne vaut que par geste.
  it("garde cinq pièces au plus, en plusieurs gestes compris", async () => {
    lacher("a.csv", "b.csv", "c.csv");
    await puce("c.csv");
    lacher("d.csv", "e.csv", "f.csv");
    await puce("e.csv");
    await laisserPasser();

    expect(boutonsRetirer().map((b) => b.getAttribute("aria-label") ?? b.textContent)).toEqual(
      ["a", "b", "c", "d", "e"].map((n) => `Retirer ${n}.csv`),
    );
  });

  // Bug attrapé : le trombone ouvre le sélecteur de la palette, qui dépose tout de suite.
  it("le trombone joint le fichier choisi", async () => {
    const clic = vi.spyOn(HTMLInputElement.prototype, "click").mockImplementation(() => {});
    try {
      fireEvent.click(within(formulaire()).getByRole("button", { name: /^Joindre/ }));
      const selecteur = clic.mock.contexts[0] as HTMLInputElement;
      expect(selecteur.type).toBe("file");
      fireEvent.change(selecteur, { target: { files: [fichier("stocks.csv")] } });
    } finally {
      clic.mockRestore();
    }

    await puce("stocks.csv");
    await laisserPasser();
    expect(depots()).toEqual([]);
  });

  // Bug attrapé : seul le texte du presse-papiers est lu ; un fichier collé est perdu.
  it("un fichier collé dans la saisie devient une puce", async () => {
    fireEvent.paste(champ(), { clipboardData: transfert([fichier("stocks.csv")]) });

    await puce("stocks.csv");
    await laisserPasser();
    expect(depots()).toEqual([]);
  });

  // Bug attrapé : le voile annonce encore un dépôt alors que le fichier va être joint.
  it("le voile dit « Joindre au message »", async () => {
    fireEvent.dragEnter(window, {
      dataTransfer: { ...transfert([]), items: [{ kind: "file", type: "text/csv" }] },
    });

    expect(await screen.findByText("Joindre au message")).toBeTruthy();
  });
});

describe("envoyer", () => {
  // Bug attrapé : le message part avant la fin du dépôt (l'agent cherche une table absente), ou
  // porte le nom du fichier à la place de l'identifiant que le serveur a donné.
  it("dépose toutes les pièces, puis envoie le message avec leurs références", async () => {
    lacher("Ventes 2026.csv", "Note Q1.pdf");
    await puce("Note Q1.pdf");
    ecrire("voici les ventes 2026");
    envoyer();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(depots()).toEqual(["ajouter_source Ventes 2026.csv", "ajouter_document Note Q1.pdf"]);
    const rangs = appels.flatMap((a, i) =>
      a.action.startsWith("ajouter_") ? [wait.mock.invocationCallOrder[i]!] : [],
    );
    expect(Math.max(...rangs)).toBeLessThan(submit.mock.invocationCallOrder[0]!);
    expect(partis()).toEqual([
      {
        texte: "voici les ventes 2026",
        pieces: [
          { nature: "source", id: "ventes_2026", nom: "Ventes 2026.csv" },
          { nature: "document", id: "note-q1", nom: "Note Q1.pdf" },
        ],
      },
    ]);
    await waitFor(() => expect(boutonsRetirer()).toEqual([]));
    expect(champ().value).toBe("");
  });

  // Bug attrapé : « Envoyer » reste inactif sans texte, ou un message vide part.
  it("un message sans texte part avec une pièce, sous le nom du fichier", async () => {
    expect(boutonEnvoyer().disabled).toBe(true);
    lacher("ventes.csv");
    await puce("ventes.csv");
    envoyer();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(partis()).toEqual([
      {
        texte: "Fichier joint : ventes.csv",
        pieces: [{ nature: "source", id: "ventes", nom: "ventes.csv" }],
      },
    ]);
  });

  // Bug attrapé : le message part sans la pièce refusée, le texte est perdu, ou la pièce déjà
  // déposée l'est une seconde fois (la source est remplacée par elle-même, une dérive est notée).
  it("un refus garde le texte et les puces ; le second envoi ne redépose que la pièce refusée", async () => {
    refus = { "Note Q1.pdf": "Document trop volumineux." };
    lacher("stocks.csv", "Note Q1.pdf");
    await puce("Note Q1.pdf");
    ecrire("Résume tout");
    envoyer();

    await attendrePuce("Note Q1.pdf", "Document trop volumineux.");
    await laisserPasser();
    expect(submit).not.toHaveBeenCalled();
    expect(champ().value).toBe("Résume tout");
    await puce("stocks.csv");

    refus = {};
    envoyer();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(depots()).toEqual([
      "ajouter_source stocks.csv",
      "ajouter_document Note Q1.pdf",
      "ajouter_document Note Q1.pdf",
    ]);
    expect(partis()[0]).toEqual({
      texte: "Résume tout",
      pieces: [
        { nature: "source", id: "stocks", nom: "stocks.csv" },
        { nature: "document", id: "note-q1", nom: "Note Q1.pdf" },
      ],
    });
  });

  // Bug attrapé : la première feuille est prise d'office, ou le message part sans la source.
  it("un classeur à deux feuilles attend le choix, puis part avec la table de la feuille", async () => {
    lacher("budget.xlsx");
    await puce("budget.xlsx");
    ecrire("Analyse ce budget");
    envoyer();

    const fevrier = await within(await puce("budget.xlsx")).findByRole("button", {
      name: /Février/,
    });
    within(await puce("budget.xlsx")).getByRole("button", { name: /Janvier/ });
    await laisserPasser();
    expect(submit).not.toHaveBeenCalled();
    expect(champ().value).toBe("Analyse ce budget");

    fireEvent.click(fevrier);

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(depots().at(-1)).toBe("ajouter_source budget.xlsx Février");
    const [parti] = partis();
    expect(parti?.texte).toBe("Analyse ce budget");
    expect(parti?.pieces).toMatchObject([{ nature: "source", id: "budget_fevrier" }]);
  });
});

describe("les pièces suivent leur message", () => {
  const PIECE: PieceJointe = { nature: "source", id: "ventes", nom: "ventes.csv" };
  const envoye = () =>
    new HumanMessage({
      id: "m-1",
      content: "voici les ventes",
      additional_kwargs: { pieces: [PIECE] },
    });
  const bulle = () => screen.getByText("voici les ventes").closest("li")!;
  const ERREUR = { classe: "reseau", message: "Coupure.", reessayable: true, remise_a: null };

  // Bug attrapé : à la réouverture d'un fil, la bulle ne dit plus quel fichier était joint.
  it("la bulle d'un message relu montre sa pièce", () => {
    changerFlux({ messages: [envoye()] });

    expect(bulle().textContent).toContain("ventes.csv");
  });

  // Bug attrapé : la file ne garde que le texte ; ou le dépôt attend la fin du tour, et un refus
  // n'est connu que quand l'utilisateur est parti.
  it("pendant un tour, dépose tout de suite et met en file le message avec ses pièces", async () => {
    changerFlux({ isLoading: true, messages: [new HumanMessage("Première question")] });
    lacher("stocks.csv");
    await puce("stocks.csv");
    ecrire("Et les stocks ?");
    envoyer();

    const file = await screen.findByRole("region", { name: "File de messages" });
    expect(file.textContent).toContain("Et les stocks ?");
    expect(depots()).toEqual(["ajouter_source stocks.csv"]);
    expect(submit).not.toHaveBeenCalled();

    changerFlux({ isLoading: false });

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(partis()).toEqual([
      {
        texte: "Et les stocks ?",
        pieces: [{ nature: "source", id: "stocks", nom: "stocks.csv" }],
      },
    ]);
    expect(depots()).toHaveLength(1);
  });

  // Bug attrapé : le message modifié repart sans sa pièce, ou le fichier est redéposé ; la puce
  // d'un message déjà envoyé se laisse retirer.
  it("un message modifié, puis réessayé après un échec, garde ses pièces sans nouveau dépôt", async () => {
    changerFlux({ messages: [envoye()] });
    fireEvent.click(within(bulle()).getByRole("button", { name: "Modifier ce message" }));
    await waitFor(() => expect(champ().value).toBe("voici les ventes"));
    expect(boutonsRetirer()).toEqual([]);
    ecrire("voici les ventes nettes");
    envoyer();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    changerFlux({ values: { erreur: ERREUR } });
    fireEvent.click(await screen.findByRole("button", { name: "Réessayer" }));

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
    const attendu = { texte: "voici les ventes nettes", pieces: [PIECE] };
    expect(partis()).toEqual([attendu, attendu]);
    expect(submit.mock.calls.map(([, options]) => options.forkFrom)).toEqual([
      "avant-m-1",
      "avant-m-1",
    ]);
    expect(depots()).toEqual([]);
  });

  // Garde de régression (vert avant la spec 91). Bug attrapé : « Réessayer » renvoie le message
  // pour porter ses pièces, qui apparaît deux fois dans le fil ; il y est déjà, avec elles.
  it("« Réessayer » rejoue le tour sans renvoyer le message ni redéposer", async () => {
    changerFlux({ messages: [envoye()], values: { erreur: ERREUR } });
    fireEvent.click(await screen.findByRole("button", { name: "Réessayer" }));

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(submit.mock.calls[0]?.[0]).not.toHaveProperty("messages");
    expect(depots()).toEqual([]);
  });

  // Bug attrapé : agent coupé, « Réessayer » rejoue la question d'avant et perd le message ; ou il le
  // renvoie sans sa pièce, ou sous un autre id (il apparaîtrait deux fois si l'agent l'avait reçu).
  it("un message que l'agent n'a jamais reçu repart avec ses pièces, sous le même id", async () => {
    lacher("stocks.csv");
    await puce("stocks.csv");
    ecrire("Et les stocks ?");
    envoyer();
    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    const [premier] = submit.mock.calls[0]![0].messages!;
    faux.statut = "failed";
    changerFlux({ messages: [premier!], error: new TypeError("Failed to fetch") });
    fireEvent.click(await screen.findByRole("button", { name: "Réessayer" }));

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(2));
    const attendu = {
      texte: "Et les stocks ?",
      pieces: [{ nature: "source", id: "stocks", nom: "stocks.csv" }],
    };
    expect(partis()).toEqual([attendu, attendu]);
    expect(submit.mock.calls[1]![0].messages![0]!.id).toBe(premier!.id);
    expect(depots()).toHaveLength(1);
  });
});

// Défauts trouvés à la relecture de la spec 91.
describe("relecture", () => {
  const normale = wait.getMockImplementation()!;
  afterEach(() => {
    wait.mockImplementation(normale);
  });

  type Appel = Parameters<typeof normale>;
  /** Détourne les demandes pour lesquelles `autre` rend une réponse ; le reste est inchangé. */
  function detourner(autre: (entree: Entree, suite: () => ReturnType<typeof normale>) => unknown) {
    wait.mockImplementation((...args: Appel) => {
      const detour = autre(args[2]?.input as Entree, () => normale(...args));
      return (detour ?? normale(...args)) as ReturnType<typeof normale>;
    });
  }
  /** Retient la réponse d'un dépôt jusqu'à `lacherDepot()`. */
  function retenirDepot(nom: string) {
    let liberer = () => {};
    const porte = new Promise<void>((resolve) => (liberer = resolve));
    detourner((entree, suite) =>
      entree.action === "ajouter_source" && entree.nom_fichier === nom
        ? porte.then(suite)
        : undefined,
    );
    return () => act(async () => liberer());
  }
  /** Le dépôt retenu a été demandé (il n'entre dans `appels` qu'une fois lâché). */
  const depotDemande = () =>
    waitFor(() =>
      expect(wait.mock.calls.map(([, , c]) => (c?.input as Entree).action)).toContain(
        "ajouter_source",
      ),
    );
  const feuille = async (nom: RegExp) =>
    within(await puce("budget.xlsx")).findByRole("button", { name: nom });

  it("une pièce ajoutée pendant le dépôt est déposée et jointe", async () => {
    const lacherDepot = retenirDepot("stocks.csv");
    lacher("stocks.csv");
    await puce("stocks.csv");
    ecrire("Regarde");
    envoyer();
    await depotDemande();
    lacher("Note Q1.pdf");
    await puce("Note Q1.pdf");
    await lacherDepot();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(partis()[0]?.pieces.map((p) => p.nom)).toEqual(["stocks.csv", "Note Q1.pdf"]);
  });

  it("deux fichiers de la même table : le second est refusé avant tout dépôt", async () => {
    lacher("ventes.csv", "Ventes.tsv");
    await puce("Ventes.tsv");
    ecrire("Compare");
    envoyer();

    await attendrePuce("Ventes.tsv", "Même source que ventes.csv");
    await laisserPasser();
    expect(depots()).toEqual([]);
    expect(submit).not.toHaveBeenCalled();
  });

  it("une feuille qui remplace une source l'annonce et attend un second envoi", async () => {
    detourner((entree) =>
      entree.action === "prevoir_depot" && entree.nom_fichier === "budget.xlsx"
        ? Promise.resolve({
            ok: true,
            erreur: null,
            resultat: entree.feuille
              ? { destination: "source", table: "budget_fevrier", remplace: true }
              : { destination: "source", table: "budget", remplace: true },
          })
        : undefined,
    );
    lacher("budget.xlsx");
    await attendrePuce("budget.xlsx", "remplace la source budget");
    ecrire("Analyse");
    envoyer();
    await feuille(/Février/);
    expect((await puce("budget.xlsx")).textContent).not.toContain("remplace");
    fireEvent.click(await feuille(/Février/));

    await attendrePuce("budget.xlsx", "remplace la source budget_fevrier");
    await laisserPasser();
    expect(submit).not.toHaveBeenCalled();
    const previsions = wait.mock.calls
      .map(([, , c]) => c?.input as Entree)
      .filter((a) => a.action === "prevoir_depot");
    expect(previsions.at(-1)?.feuille).toBe("Février");
    envoyer();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(depots().at(-1)).toBe("ajouter_source budget.xlsx Février");
  });

  it("une conversation quittée pendant le dépôt arrête les dépôts", async () => {
    const lacherDepot = retenirDepot("stocks.csv");
    lacher("stocks.csv", "Note Q1.pdf");
    await puce("Note Q1.pdf");
    envoyer();
    await depotDemande();
    // Un seul bouton à l'écran : dans la barre, ouverte ici (spec 107).
    fireEvent.click(screen.getByRole("button", { name: "Nouvelle conversation" }));
    await lacherDepot();
    await laisserPasser();

    expect(depots()).toEqual(["ajouter_source stocks.csv"]);
    expect(submit).not.toHaveBeenCalled();
  });

  it("la relecture d'un projet quitté entre-temps est ignorée", async () => {
    const { useProjets } = await import("@/features/projets/useProjets");
    const { result, unmount } = renderHook(() => useProjets());
    await waitFor(() => expect(result.current.ouvert?.id).toBe("ventes"));
    let liberer = () => {};
    const porte = new Promise<void>((resolve) => (liberer = resolve));
    detourner((entree, suite) => {
      if (entree.action !== "ouvrir") return undefined;
      const lue = (id: string) =>
        suite().then((s) => ({ ...s, resultat: { ...(s.resultat as object), id } }));
      return entree.projet === "ventes" ? porte.then(() => lue("ventes")) : lue("autre");
    });
    let relecture = Promise.resolve();
    act(() => {
      relecture = result.current.rafraichir();
    });
    act(() => result.current.choisir("autre"));
    await waitFor(() => expect(result.current.ouvert?.id).toBe("autre"));
    await act(async () => {
      liberer();
      await relecture;
    });

    expect(result.current.ouvert?.id).toBe("autre");
    unmount();
  });

  it("le champ est en lecture seule pendant le dépôt, sans perdre le focus", async () => {
    const lacherDepot = retenirDepot("stocks.csv");
    refus = { "Note Q1.pdf": "Refusé." };
    lacher("stocks.csv", "Note Q1.pdf");
    await puce("Note Q1.pdf");
    ecrire("Regarde");
    champ().focus();
    fireEvent.keyDown(champ(), { key: "Enter" });
    await waitFor(() => expect(champ().readOnly).toBe(true));
    expect(document.activeElement).toBe(champ());
    ecrire("autre texte");
    expect(champ().value).toBe("Regarde");
    await lacherDepot();

    await attendrePuce("Note Q1.pdf", "Refusé.");
    await waitFor(() => expect(champ().readOnly).toBe(false));
  });

  it("une feuille choisie pendant le dépôt d'un autre fichier fait partir le message", async () => {
    const lacherDepot = retenirDepot("stocks.csv");
    lacher("budget.xlsx", "stocks.csv");
    await puce("stocks.csv");
    ecrire("Analyse");
    envoyer();
    fireEvent.click(await feuille(/Février/));
    await lacherDepot();

    await waitFor(() => expect(submit).toHaveBeenCalledTimes(1));
    expect(partis()[0]?.pieces.map((p) => p.id)).toEqual(["budget_fevrier", "stocks"]);
  });

  it("le plafond de pièces ne relance pas une file retenue", async () => {
    changerFlux({ isLoading: true, messages: [new HumanMessage("Première question")] });
    ecrire("Ensuite");
    envoyer();
    await screen.findByRole("region", { name: "File de messages" });
    changerFlux({
      isLoading: false,
      values: { erreur: { classe: "reseau", message: "x", reessayable: true, remise_a: null } },
    });
    lacher("a.csv", "b.csv", "c.csv", "d.csv", "e.csv", "f.csv");
    expect(await screen.findByText(/5 pièces au plus/)).toBeTruthy();
    fireEvent.click(await within(formulaire()).findByRole("button", { name: "Retirer a.csv" }));
    await laisserPasser();

    expect(screen.queryByText(/5 pièces au plus/)).toBeNull();
    expect(submit).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Envoyer la file" })).toBeTruthy();
  });

  it("un document joint est dit « joint par toi »", async () => {
    const { libelleOrigineCharge } = await import("./documentsCharges");

    expect(libelleOrigineCharge("piece")).toBe("joint par toi");
    expect(libelleOrigineCharge("mention")).toBe("cité par toi");
  });
});

describe("la barre des sources", () => {
  // Garde de régression (vert avant la spec 91). Bug attrapé : la zone « Ajouter une source » joint
  // au message au lieu de déposer.
  it("dépose tout de suite, sans puce", async () => {
    const zone = await screen.findByLabelText("Choisir des fichiers à ajouter comme sources");
    fireEvent.change(zone, { target: { files: [fichier("stocks.csv")] } });

    await waitFor(() => expect(depots()).toEqual(["ajouter_source stocks.csv"]));
    expect(boutonsRetirer()).toEqual([]);
  });
});
