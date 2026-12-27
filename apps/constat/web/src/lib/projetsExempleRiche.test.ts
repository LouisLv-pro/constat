import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";
import type { FicheProjet } from "@/lib/projets";

// Spec 84 (relecture) : la création de l'exemple riche depuis la palette ou l'accueil. Une
// seconde demande pendant une création ne lance pas de second run ; une progression lue après
// la fin, ou répétée, n'est pas rendue (le bouton resterait sur « Dépôt de… », désactivé).

const FICHE: FicheProjet = {
  id: "exemple-orvane",
  nom: "Exemple : Orvane",
  cree_le: "2026-12-17T10:00:00+00:00",
};

interface Attente<T> {
  promesse: Promise<T>;
  tenir: (valeur: T) => void;
}

function attente<T>(): Attente<T> {
  let tenir: (valeur: T) => void = () => {};
  const promesse = new Promise<T>((r) => {
    tenir = r;
  });
  return { promesse, tenir };
}

/** Faux graphe `projet` : chaque `creer_exemple_riche` attend que le test le libère. */
function serveur() {
  const runs: Attente<unknown>[] = [];
  const wait = vi.fn(async (_fil: null, _assistant: string, payload?: { input?: unknown }) => {
    const entree = (payload?.input ?? {}) as Record<string, unknown>;
    if (entree.action !== "creer_exemple_riche") return { ok: true, erreur: null, resultat: null };
    const run = attente<unknown>();
    runs.push(run);
    return run.promesse;
  });
  projets.definirClient({ runs: { wait } } as unknown as Parameters<
    typeof projets.definirClient
  >[0]);
  return runs;
}

function reponse(texte: string | null): Response {
  return { ok: true, json: async () => ({ texte }) } as unknown as Response;
}

afterEach(() => {
  projets.definirClient(undefined);
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("creerExempleRiche (spec 84)", () => {
  it("refuse une seconde création pendant la première, sans second run, puis en permet une après", async () => {
    // Bug attrapé : la commande de palette relancée pendant la création crée « Exemple : Orvane 2 ».
    const runs = serveur();

    const premiere = projets.creerExempleRiche();
    await expect(projets.creerExempleRiche()).rejects.toThrow(/déjà en cours/);
    await vi.waitFor(() => expect(runs).toHaveLength(1));
    runs[0]?.tenir({ ok: true, erreur: null, resultat: FICHE });
    await expect(premiere).resolves.toEqual(FICHE);

    const apres = projets.creerExempleRiche();
    await vi.waitFor(() => expect(runs).toHaveLength(2));
    runs[1]?.tenir({ ok: false, erreur: "boum", resultat: null });
    await expect(apres).rejects.toThrow("boum");
    // Un échec libère aussi le verrou.
    const encore = projets.creerExempleRiche();
    await vi.waitFor(() => expect(runs).toHaveLength(3));
    runs[2]?.tenir({ ok: true, erreur: null, resultat: FICHE });
    await expect(encore).resolves.toEqual(FICHE);
  });

  it("ne rend pas une progression arrivée après la fin de la création", async () => {
    // Bug attrapé : une lecture partie juste avant la fin répond après ; le bouton de l'accueil
    // repasse sur « Préparation du projet… » et reste désactivé.
    vi.useFakeTimers();
    const runs = serveur();
    const lecture = attente<Response>();
    vi.stubGlobal(
      "fetch",
      vi.fn(() => lecture.promesse),
    );
    const vus: string[] = [];

    const creation = projets.creerExempleRiche((texte) => vus.push(texte));
    await vi.advanceTimersByTimeAsync(800);
    expect(fetch).toHaveBeenCalledTimes(1);
    runs[0]?.tenir({ ok: true, erreur: null, resultat: FICHE });
    await expect(creation).resolves.toEqual(FICHE);
    lecture.tenir(reponse("Préparation du projet…"));
    await vi.advanceTimersByTimeAsync(2000);

    expect(vus).toEqual([]);
  });

  it("rend chaque texte de progression une fois, même lu plusieurs fois", async () => {
    // Bug attrapé : la palette réannonce la même étape toutes les 800 ms.
    vi.useFakeTimers();
    const runs = serveur();
    const textes = ["Dépôt de clients…", "Dépôt de clients…", "Dépôt de commandes…", null];
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => reponse(textes.shift() ?? null)),
    );
    const vus: string[] = [];

    const creation = projets.creerExempleRiche((texte) => vus.push(texte));
    await vi.advanceTimersByTimeAsync(800 * 4);
    runs[0]?.tenir({ ok: true, erreur: null, resultat: FICHE });
    await creation;

    expect(vus).toEqual(["Dépôt de clients…", "Dépôt de commandes…"]);
  });
});
