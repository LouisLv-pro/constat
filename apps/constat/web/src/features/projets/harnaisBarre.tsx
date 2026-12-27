// Harnais des tests de la barre (specs 69 et 70) : faux serveurs du graphe `projet` et des fils,
// stubs de jsdom, requêtes qui tiennent compte d'un niveau caché par `inert` ou `aria-hidden`.
// Pas un fichier de test : importé par `barreNiveaux.test.tsx` et `lignesBarre.test.tsx`.
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, vi } from "vitest";
import * as conversations from "@/lib/conversations";
import { CLE_ETAT } from "@/lib/etatInterface";
import * as projets from "@/lib/projets";
import type { FicheProjet, FicheSupport } from "@/lib/projets";

/** Fiche de la liste, avec les champs que la spec 69 ajoute (contrat supposé). */
export type FicheListee = FicheProjet & {
  ordre?: string;
  nb_supports?: number;
  derniere_activite?: string;
};

type EtatLigne = { epingle?: boolean; archive?: boolean; titre?: string; ordre?: string };
type Entree = Record<string, unknown> & { action: string };

/** Valeur d'une table du faux serveur ; un projet inconnu est une erreur du test. */
function de<T>(table: Record<string, T>, id: string): T {
  const valeur = table[id];
  if (valeur === undefined) throw new Error(`Projet inconnu du faux serveur : ${id}`);
  return valeur;
}

export const BILAN: FicheSupport = {
  support: "bilan",
  version: 2,
  versions: 2,
  titre: "Bilan T3",
  diapositives: 3,
  avertissements: [],
  publie_le: "2026-12-02T09:00:00Z",
};

export const REVUE: FicheSupport = {
  support: "revue",
  version: 1,
  versions: 1,
  titre: "Revue mensuelle",
  diapositives: 2,
  avertissements: [],
  publie_le: "2026-12-03T09:00:00Z",
};

/**
 * Faux graphe `projet` en mémoire : `ventes` (deux supports, une conversation) et `stocks`.
 * `ouvrir` fusionne l'état des lignes (`etat_support`) dans la fiche de chaque support : c'est le
 * contrat supposé de la décision 0020 côté interface.
 */
export function serveurProjets() {
  const fiches: Record<string, FicheListee> = {
    ventes: {
      id: "ventes",
      nom: "Ventes",
      cree_le: "2026-11-01T09:00:00Z",
      nb_supports: 2,
      derniere_activite: "2026-12-03T09:00:00Z",
    },
    stocks: {
      id: "stocks",
      nom: "Stocks",
      cree_le: "2026-10-01T09:00:00Z",
      nb_supports: 0,
      derniere_activite: "2026-10-01T09:00:00Z",
    },
  };
  const supports: Record<string, FicheSupport[]> = { ventes: [BILAN, REVUE], stocks: [] };
  const lignes: Record<string, Record<string, EtatLigne>> = { ventes: {}, stocks: {} };
  const appels: Entree[] = [];

  function ouvrir(id: string) {
    return {
      ...fiches[id],
      sources: [],
      contrats: {},
      termes: [],
      relations: [],
      glossaire: "",
      memoire: "",
      marque: null,
      supports: de(supports, id).map((s) => ({ ...s, ...de(lignes, id)[s.support] })),
      automatisations: [],
      evenements: [],
      metriques: [],
      documents: [],
      certifiees: [],
    };
  }

  function repondre(entree: Entree): unknown {
    const id = String(entree.projet ?? "");
    switch (entree.action) {
      case "lister":
        return Object.values(fiches).filter((f) => entree.inclure_archives || !f.archive);
      case "ouvrir":
        return ouvrir(id);
      case "definir_etat_projet": {
        const { epingle, archive, ordre } = entree as EtatLigne;
        const champs = Object.entries({ epingle, archive, ordre }).filter(
          ([, v]) => v !== undefined,
        );
        fiches[id] = { ...de(fiches, id), ...Object.fromEntries(champs) };
        return fiches[id];
      }
      case "etat_support": {
        const support = String(entree.support);
        const { epingle, archive, titre, ordre } = entree as EtatLigne;
        const champs = Object.entries({ epingle, archive, titre, ordre }).filter(
          ([, v]) => v !== undefined,
        );
        const etats = de(lignes, id);
        etats[support] = { ...etats[support], ...Object.fromEntries(champs) };
        return ouvrir(id).supports.find((s) => s.support === support) ?? null;
      }
      case "supprimer_support":
        supports[id] = de(supports, id).filter((s) => s.support !== entree.support);
        return null;
      case "diagnostiquer":
        return [];
      default:
        return null;
    }
  }

  const wait = vi.fn(async (_fil: null, _assistant: string, payload?: { input?: unknown }) => {
    const entree = payload?.input as Entree;
    appels.push(entree);
    return { ok: true, erreur: null, resultat: repondre(entree) };
  });
  projets.definirClient({ runs: { wait } });

  return {
    appels,
    /** Entrées reçues pour une action donnée. */
    actions: (action: string) => appels.filter((a) => a.action === action),
  };
}

/** Faux serveur des fils : une conversation dans `ventes`, aucune dans `stocks`. */
export function serveurFils() {
  const fil = {
    thread_id: "fil-ancien",
    updated_at: "2026-12-02T09:00:00Z",
    metadata: { projet: "ventes", titre: "CA par ville" },
    status: "idle",
  };
  conversations.definirClient({
    threads: {
      create: async ({ metadata }) => ({
        thread_id: "fil-neuf",
        updated_at: "2026-12-14T09:00:00Z",
        metadata,
      }),
      search: async ({ metadata }) => (metadata.projet === "ventes" ? [fil] : []),
      update: async () => ({}),
      getState: async () => ({ values: { messages: [] } }),
      delete: async () => undefined,
      get: async () => fil,
      // Le point de reprise d'avant le premier message (`m-1`).
      getHistory: async () => [
        { checkpoint: { checkpoint_id: "avant-m-1" }, values: { messages: [] } },
      ],
    },
  });
}

/** Stubs de ce que jsdom n'a pas, fenêtre large (barre fixe), état d'interface vide. */
export function preparerDom({ dernierProjet }: { dernierProjet?: string } = {}) {
  window.localStorage.clear();
  window.sessionStorage.clear();
  // Groupes dépliés (spec 09 : état par section) : les lignes des supports sont dans le DOM.
  const sections = { conversations: true, sources: true, supports: true };
  window.localStorage.setItem(
    CLE_ETAT,
    JSON.stringify({ version: 1, sections, dernierProjet: dernierProjet ?? null }),
  );
  Object.defineProperty(window, "innerWidth", { configurable: true, value: 1600 });
  // Animations coupées (`prefers-reduced-motion`) : les tests ne dépendent d'aucune transition.
  window.matchMedia = ((requete: string) => ({
    matches: requete.includes("reduce"),
    media: requete,
    onchange: null,
    addEventListener: () => {},
    removeEventListener: () => {},
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
  Element.prototype.scrollIntoView ??= () => {};
  Element.prototype.hasPointerCapture ??= () => false;
  Element.prototype.setPointerCapture ??= () => {};
  Element.prototype.releasePointerCapture ??= () => {};
}

export function nettoyer() {
  cleanup();
  projets.definirClient(undefined);
  conversations.definirClient(undefined);
  window.localStorage.clear();
  window.sessionStorage.clear();
}

/** Monte l'app entière (les composants lourds sont remplacés par `vi.mock` dans le test). */
export async function monterApp() {
  const { default: App } = await import("@/App");
  return render(<App />);
}

/** Dans un niveau caché : `inert`, `hidden`, ou `aria-hidden` (le lecteur d'écran ne le lit pas). */
export function cache(element: Element): boolean {
  // `data-aria-hidden` : posé par Radix sur tout le reste de l'app quand un menu ou une boîte
  // modale est ouvert ; ce n'est pas un niveau caché de la barre.
  return element.closest("[inert],[hidden],[aria-hidden='true']:not([data-aria-hidden])") !== null;
}

/** La zone centrale (faux `Chat` des tests), même sous l'`aria-hidden` d'une boîte modale. */
export function conversation(): HTMLElement {
  const zone = document.querySelector<HTMLElement>("[data-projet]");
  if (!zone) throw new Error("Aucune conversation affichée.");
  return zone;
}

/** Le volet du support (faux `Support` des tests), ou `null` s'il est fermé. */
export function supportOuvert(): HTMLElement | null {
  return document.querySelector<HTMLElement>("[data-support]");
}

/**
 * Ni lu ni atteignable au clavier : sous `inert` ou `hidden`, ou sous `aria-hidden` et hors de la
 * tabulation (`tabindex` négatif).
 */
export function inerte(element: HTMLElement): boolean {
  if (element.closest("[inert],[hidden]")) return true;
  const muet = element.closest("[aria-hidden='true']:not([data-aria-hidden])") !== null;
  return muet && element.tabIndex < 0;
}

function portee(): HTMLElement {
  return document.querySelector<HTMLElement>("aside") ?? document.body;
}

/** Boutons de la barre au nom donné, visibles (hors du niveau caché). */
export function boutonsVisibles(nom: RegExp): HTMLElement[] {
  return within(portee())
    .queryAllByRole("button", { name: nom, hidden: true })
    .filter((b) => !cache(b));
}

/** Tous les boutons de la barre au nom donné, cachés compris. */
export function tousLesBoutons(nom: RegExp): HTMLElement[] {
  return within(portee()).queryAllByRole("button", { name: nom, hidden: true });
}

/** Le bouton « Projets » de l'en-tête du niveau 2 (retour au niveau 1). */
export const RETOUR = /^(?!.*(filtrer|actions pour)).*projets/i;

export function boutonRetour(): HTMLElement | undefined {
  const [bouton] = boutonsVisibles(RETOUR);
  return bouton;
}

export async function trouverBoutonRetour(): Promise<HTMLElement> {
  await screen.findAllByRole("button", { name: RETOUR, hidden: true });
  const bouton = boutonRetour();
  if (!bouton) throw new Error("Aucun bouton « Projets » visible dans la barre.");
  return bouton;
}

/** La ligne visible d'un projet ou d'un support (nom accessible qui commence par `nom`). */
export function ligne(nom: string): HTMLElement | undefined {
  const motif = new RegExp(`^${nom}`);
  return boutonsVisibles(motif).find(
    (b) => !/actions pour/i.test(b.getAttribute("aria-label") ?? ""),
  );
}

/**
 * Attend la ligne visible `nom` d'un groupe du niveau 2. Si le groupe `groupe` est replié (clé de
 * section renommée par l'implémentation), le déplie d'abord.
 */
export async function attendreLigne(nom: string, groupe = /^Supports/): Promise<HTMLElement> {
  await waitFor(() => {
    if (ligne(nom)) return;
    const replie = boutonsVisibles(groupe).find((b) => b.getAttribute("aria-expanded") === "false");
    if (replie) fireEvent.click(replie);
    expect(ligne(nom)).toBeDefined();
  });
  return ligne(nom)!;
}

/** Le bouton « … » d'une ligne : l'autre bouton de son élément de liste. */
export function boutonMenu(ligneVisible: HTMLElement): HTMLElement {
  const element = ligneVisible.closest("li") ?? ligneVisible.parentElement;
  if (!element) throw new Error("Ligne hors liste.");
  const [menu] = within(element)
    .queryAllByRole("button", { hidden: true })
    .filter((b) => b !== ligneVisible);
  if (!menu) throw new Error("Aucun bouton de menu sur la ligne.");
  return menu;
}
