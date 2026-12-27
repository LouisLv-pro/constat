// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { ListeModeles, ModeleCatalogue } from "@/lib/projets";

// Spec 94 : la carte « Modèle par défaut » (`ChoixModeleDefaut`), partagée par l'accueil et la
// conversation. Forme fixée par ces tests : une région nommée « Modèle par défaut », des radios
// nommés comme les modèles, « Utiliser ce modèle ». La carte ne se masque pas seule : `onChoisi`
// demande au parent de relire le catalogue, et l'état `pret` la retire.
// Seul le réseau est simulé (`definirReglages`). Composant chargé à l'exécution.

const { definirReglages } = vi.hoisted(() => ({
  definirReglages: vi.fn<(valeurs: Record<string, string | number>) => Promise<unknown>>(),
}));

vi.mock("@/lib/projets", async (importOriginal) => {
  const original = await importOriginal<Record<string, unknown>>();
  return { ...original, definirReglages };
});

interface DefautEtat {
  etat: "pret" | "a_choisir" | "indisponible" | "aucun_modele" | "aucun_fournisseur";
  raison: string | null;
  fixe: boolean;
}

type CatalogueTest = ListeModeles & { defaut_etat?: DefautEtat };

type OuvrirParametres = (
  rubrique: string,
  cible?: { fournisseur?: string; ajout?: boolean },
) => void;

interface PropsCarte {
  catalogue: CatalogueTest | null;
  sensible?: boolean;
  onChoisi: () => void;
  onOuvrirParametres: OuvrirParametres;
}

const CHEMIN = "./ChoixModeleDefaut";

async function composant(): Promise<ComponentType<PropsCarte>> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as {
    ChoixModeleDefaut?: ComponentType<PropsCarte>;
  };
  if (!module.ChoixModeleDefaut) throw new Error("ChoixModeleDefaut absent");
  return module.ChoixModeleDefaut;
}

const ANTHROPIC = { id: "anthropic", nom: "Anthropic" };
const GEMINI = { id: "gemini", nom: "Google Gemini" };
const DEEPSEEK = { id: "deepseek", nom: "DeepSeek" };

function modele(
  id: string,
  nom: string,
  fournisseur: { id: string; nom: string },
  plus: Partial<ModeleCatalogue> = {},
): ModeleCatalogue {
  return {
    id,
    nom,
    statut: "courant",
    cache: "aucun",
    prix: { entree: 3, sortie: 15 },
    capacites_inconnues: false,
    capacites: {
      appel_outils: true,
      choix_outil: true,
      niveaux_raisonnement: [],
      fenetre: null,
      sortie_max: null,
    },
    permis: true,
    locale: false,
    raisonnement: { niveau: null, ignore: false },
    fournisseur,
    disponible: true,
    raison: null,
    ...plus,
  };
}

const OPUS = modele("anthropic:claude-opus-5-5", "Opus 5.5", ANTHROPIC);
const GEMINI_PRO = modele("gemini:gemini-4-pro", "Gemini 4 Pro", GEMINI, {
  prix: { entree: 2, sortie: 12 },
});
const DEEPSEEK_CHAT = modele("deepseek:deepseek-chat", "DeepSeek Chat", DEEPSEEK, {
  disponible: false,
  permis: false,
  raison: "clé refusée",
});
const LOCAL = modele(
  "ollama:qwen",
  "Qwen local",
  { id: "ollama", nom: "Ollama" },
  { locale: true, prix: null },
);

const A_CHOISIR: DefautEtat = { etat: "a_choisir", raison: null, fixe: false };
const PRET: DefautEtat = { etat: "pret", raison: null, fixe: false };

function catalogue(
  modeles: ModeleCatalogue[],
  defaut: string,
  defaut_etat?: DefautEtat,
): CatalogueTest {
  return {
    modeles,
    fichier_utilisateur: "absent",
    defaut,
    niveau_raisonnement: null,
    budget_cout_par_fil: null,
    cles: {},
    ...(defaut_etat ? { defaut_etat } : {}),
  };
}

const NOM_CARTE = "Modèle par défaut";
const UTILISER = { name: "Utiliser ce modèle" };

async function monter(props: Partial<PropsCarte>) {
  const Carte = await composant();
  const onChoisi = vi.fn<() => void>();
  const onOuvrirParametres = vi.fn<OuvrirParametres>();
  const vue = (p: Partial<PropsCarte>) => (
    <TooltipProvider>
      <Carte catalogue={null} onChoisi={onChoisi} onOuvrirParametres={onOuvrirParametres} {...p} />
    </TooltipProvider>
  );
  const rendu = render(vue(props));
  return {
    onChoisi,
    onOuvrirParametres,
    rerendre: (p: Partial<PropsCarte>) => rendu.rerender(vue(p)),
  };
}

function carte(): HTMLElement {
  return screen.getByRole("region", { name: NOM_CARTE });
}

/** Un radio natif ou ARIA, coché ou non. */
function coche(radio: HTMLElement): boolean {
  return radio instanceof HTMLInputElement
    ? radio.checked
    : radio.getAttribute("aria-checked") === "true";
}

/** Un lien d'action, rendu en bouton ou en lien. */
function action(nom: string): HTMLElement {
  return screen.queryByRole("link", { name: nom }) ?? screen.getByRole("button", { name: nom });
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
  definirReglages.mockReset();
  definirReglages.mockResolvedValue({ reglages: [], ignores: [] });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ChoixModeleDefaut, à choisir", () => {
  // Bug attrapé : un modèle sans clé proposé dans la liste ; ou le premier modèle coché d'office,
  // qu'un clic distrait enregistre (constat aurait choisi un modèle payant).
  it("propose les modèles utilisables par fournisseur, avec leur prix, sans en cocher", async () => {
    const user = userEvent.setup();
    await monter({
      catalogue: catalogue([OPUS, GEMINI_PRO, DEEPSEEK_CHAT], OPUS.id, A_CHOISIR),
    });

    const texte = carte().textContent ?? "";
    expect(texte).toContain("Choisis le modèle que constat utilisera par défaut.");
    for (const attendu of ["Anthropic", "3 / 15 $", "Google Gemini", "2 / 12 $"]) {
      expect(texte).toContain(attendu);
    }
    const radios = within(carte()).getAllByRole("radio");
    expect(radios).toHaveLength(2);
    expect(radios[0]).toBe(screen.getByRole("radio", { name: "Opus 5.5" }));
    expect(radios[1]).toBe(screen.getByRole("radio", { name: "Gemini 4 Pro" }));
    expect(radios.map(coche)).toEqual([false, false]);

    await user.click(screen.getByRole("button", UTILISER));
    expect(definirReglages).not.toHaveBeenCalled();
  });

  // Bug attrapé : le seul modèle utilisable enregistré dès l'affichage, sans accord ; ou non
  // coché, ce qui impose un clic de plus.
  it("présélectionne un modèle seul, sans l'enregistrer avant le clic", async () => {
    const user = userEvent.setup();
    await monter({ catalogue: catalogue([OPUS, DEEPSEEK_CHAT], OPUS.id, A_CHOISIR) });

    expect(coche(screen.getByRole("radio", { name: "Opus 5.5" }))).toBe(true);
    expect(definirReglages).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", UTILISER));
    expect(definirReglages).toHaveBeenCalledWith({ MODEL: OPUS.id });
  });

  // Bug attrapé : le modèle affiché en premier enregistré au lieu du modèle coché ; ou le parent
  // jamais prévenu, et la carte reste après le choix.
  it("enregistre le modèle coché, prévient le parent, puis disparaît à l'état prêt", async () => {
    const user = userEvent.setup();
    const modeles = [OPUS, GEMINI_PRO];
    const { onChoisi, rerendre } = await monter({
      catalogue: catalogue(modeles, OPUS.id, A_CHOISIR),
    });

    await user.click(screen.getByRole("radio", { name: "Gemini 4 Pro" }));
    await user.click(screen.getByRole("button", UTILISER));

    expect(definirReglages).toHaveBeenCalledTimes(1);
    expect(definirReglages).toHaveBeenCalledWith({ MODEL: GEMINI_PRO.id });
    await vi.waitFor(() => expect(onChoisi).toHaveBeenCalledTimes(1));

    rerendre({ catalogue: catalogue(modeles, GEMINI_PRO.id, PRET) });
    expect(screen.queryByRole("region", { name: NOM_CARTE })).toBeNull();
  });

  // Bug attrapé : un refus du serveur avalé : le clic ne fait rien, sans un mot.
  it("affiche le refus du serveur et ne prévient pas le parent", async () => {
    const user = userEvent.setup();
    definirReglages.mockRejectedValue(new Error("Modèle non permis (MODEL)."));
    const { onChoisi } = await monter({ catalogue: catalogue([OPUS], OPUS.id, A_CHOISIR) });

    await user.click(screen.getByRole("button", UTILISER));

    expect((await screen.findByRole("alert")).textContent).toContain("Modèle non permis");
    expect(onChoisi).not.toHaveBeenCalled();
  });
});

describe("ChoixModeleDefaut, sans modèle utilisable", () => {
  // Bug attrapé : la raison absente ou fausse ; ou le lien ouvre Fournisseurs sans viser la carte
  // du fournisseur en cause.
  it("dit pourquoi le modèle choisi est indisponible et mène à son fournisseur", async () => {
    const user = userEvent.setup();
    const etat: DefautEtat = { etat: "indisponible", raison: "clé refusée", fixe: false };
    const { onOuvrirParametres } = await monter({
      catalogue: catalogue([OPUS, GEMINI_PRO, DEEPSEEK_CHAT], DEEPSEEK_CHAT.id, etat),
    });

    expect(carte().textContent).toContain("DeepSeek Chat n'est plus disponible : clé refusée.");
    expect(within(carte()).getAllByRole("radio")).toHaveLength(2);

    await user.click(action("Ouvrir Fournisseurs"));
    expect(onOuvrirParametres).toHaveBeenCalledWith("fournisseurs", { fournisseur: "deepseek" });
  });

  // Bug attrapé : les deux états confondus : on propose d'ajouter une clé à qui en a déjà une, ou
  // d'activer un modèle à qui n'a aucun fournisseur.
  it.each([
    {
      etat: "aucun_modele" as const,
      phrases: ["Aucun modèle actif."],
      bouton: "Activer un modèle",
      cible: undefined,
    },
    {
      etat: "aucun_fournisseur" as const,
      phrases: [
        "Aucune clé de modèle. Ajoute un fournisseur pour poser des questions.",
        "Tu peux déjà déposer et documenter tes données.",
      ],
      bouton: "Ajouter un fournisseur",
      cible: { ajout: true },
    },
  ])("$etat : dit quoi faire et y mène", async ({ etat, phrases, bouton, cible }) => {
    const user = userEvent.setup();
    const { onOuvrirParametres } = await monter({
      catalogue: catalogue([DEEPSEEK_CHAT], OPUS.id, { etat, raison: null, fixe: false }),
    });

    for (const phrase of phrases) expect(carte().textContent).toContain(phrase);
    expect(screen.queryByRole("button", UTILISER)).toBeNull();

    await user.click(action(bouton));
    expect(onOuvrirParametres).toHaveBeenCalledTimes(1);
    const [rubrique, cibleRecue] = onOuvrirParametres.mock.calls[0] ?? [];
    expect(rubrique).toBe("fournisseurs");
    expect(cibleRecue).toEqual(cible);
  });

  // Bug attrapé : la carte propose de changer un modèle fixé par l'environnement : le serveur
  // refuse l'enregistrement et l'utilisateur ne sait pas pourquoi.
  it("un modèle fixé par CONSTAT_MODEL est nommé comme tel, sans choix proposé", async () => {
    const etat: DefautEtat = { etat: "indisponible", raison: "clé absente", fixe: true };
    await monter({ catalogue: catalogue([OPUS, DEEPSEEK_CHAT], DEEPSEEK_CHAT.id, etat) });

    expect(carte().textContent).toContain("CONSTAT_MODEL");
    expect(screen.queryAllByRole("radio")).toHaveLength(0);
    expect(screen.queryByRole("button", UTILISER)).toBeNull();
  });
});

describe("ChoixModeleDefaut, projet sensible", () => {
  // Bug attrapé : un modèle distant proposé dans un projet sensible ; ou, sans modèle local, la
  // carte s'ajoute au message de la spec 34.
  it("ne propose que les modèles locaux, et rien sans modèle local", async () => {
    const { rerendre } = await monter({
      catalogue: catalogue([OPUS, LOCAL], OPUS.id, A_CHOISIR),
      sensible: true,
    });

    const radios = within(carte()).getAllByRole("radio");
    expect(radios).toHaveLength(1);
    expect(radios[0]).toBe(screen.getByRole("radio", { name: "Qwen local" }));

    rerendre({ catalogue: catalogue([OPUS], OPUS.id, A_CHOISIR), sensible: true });
    expect(screen.queryByRole("region", { name: NOM_CARTE })).toBeNull();
  });
});
