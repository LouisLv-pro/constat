// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";
import type { FicheProjet } from "@/lib/projets";
import { PremierLancement } from "./PremierLancement";

// Spec 84 (interface) : à côté de « Essayer avec un exemple », l'accueil propose « Exemple riche
// (plus d'un million de lignes) ». Le choix appelle l'action `creer_exemple_riche` du graphe
// `projet`, sans projet, puis ouvre la fiche rendue (comme l'exemple de la spec 45).
// Forme fixée par ces tests : l'action passe par le client du graphe `projet` (`runs.wait`),
// comme les autres actions de `lib/projets.ts`. Le mécanisme de progression n'est pas fixé.

interface Controle {
  id: string;
  libelle: string;
  etat: "ok" | "attention" | "erreur";
  detail: string;
  remede: string;
  requis: boolean;
}

function controle(id: string, etat: Controle["etat"], requis: boolean, remede = ""): Controle {
  return { id, libelle: `Contrôle ${id}`, etat, detail: `detail ${id}`, remede, requis };
}

const TOUT_OK: Controle[] = [controle("donnees", "ok", true), controle("duckdb", "ok", true)];

const FICHE_RICHE: FicheProjet = {
  id: "exemple-orvane",
  nom: "Exemple : Orvane",
  cree_le: "2026-12-17T10:00:00+00:00",
};
const FICHE_VENTES: FicheProjet = {
  id: "exemple-ventes",
  nom: "Exemple : ventes",
  cree_le: "2026-12-17T10:00:00+00:00",
};

const RICHE = /Exemple riche \(plus d['’]un million de lignes\)/;
const SIMPLE = /Essayer avec un exemple/;

/** Faux graphe `projet` : diagnostic dicté, les deux exemples rendent leur fiche. */
function serveur(controles: Controle[] = TOUT_OK) {
  const appels: Record<string, unknown>[] = [];
  const wait = vi.fn(async (_fil: null, _assistant: string, payload?: { input?: unknown }) => {
    const entree = (payload?.input ?? {}) as Record<string, unknown>;
    appels.push(entree);
    if (entree.action === "diagnostiquer") return { ok: true, erreur: null, resultat: controles };
    if (entree.action === "creer_exemple_riche") {
      return { ok: true, erreur: null, resultat: FICHE_RICHE };
    }
    if (entree.action === "creer_exemple") {
      return { ok: true, erreur: null, resultat: FICHE_VENTES };
    }
    return { ok: true, erreur: null, resultat: null };
  });
  projets.definirClient({ runs: { wait } } as unknown as Parameters<
    typeof projets.definirClient
  >[0]);
  return appels;
}

function afficher() {
  const onAdopter = vi.fn(async (_fiche: FicheProjet) => {});
  render(
    <PremierLancement
      projets={[]}
      onChoisir={() => {}}
      onCreer={async () => {}}
      onAdopter={onAdopter}
    />,
  );
  return onAdopter;
}

afterEach(() => {
  cleanup();
  projets.definirClient(undefined);
});

describe("accueil : deux exemples (spec 84)", () => {
  it("propose l'exemple simple et l'exemple riche, tous deux actifs quand le poste est prêt", async () => {
    // Bug attrapé : le choix riche absent de l'accueil, ou il remplace l'exemple simple.
    serveur();
    afficher();

    const riche = await screen.findByRole("button", { name: RICHE });
    const simple = screen.getByRole("button", { name: SIMPLE });
    await waitFor(() => expect((riche as HTMLButtonElement).disabled).toBe(false));
    expect((simple as HTMLButtonElement).disabled).toBe(false);
  });

  it("le choix riche appelle creer_exemple_riche sans projet, puis ouvre la fiche rendue", async () => {
    // Bug attrapé : le bouton riche rappelle `creer_exemple` (on ouvre « Exemple : ventes »),
    // exige un projet, ou n'ouvre pas le projet créé.
    const appels = serveur();
    const onAdopter = afficher();
    const user = userEvent.setup();
    const riche = await screen.findByRole("button", { name: RICHE });
    await waitFor(() => expect((riche as HTMLButtonElement).disabled).toBe(false));

    await user.click(riche);

    await waitFor(() => expect(onAdopter).toHaveBeenCalledTimes(1));
    expect(onAdopter.mock.calls[0]?.[0]).toEqual(FICHE_RICHE);
    const creations = appels.filter((a) => String(a.action).startsWith("creer_exemple"));
    expect(creations).toEqual([{ action: "creer_exemple_riche" }]);
  });

  it("désactive aussi le choix riche quand un contrôle requis est en erreur", async () => {
    // Bug attrapé : le nouveau bouton ignore le diagnostic et lance une génération d'un million
    // de lignes alors que DuckDB ou le dossier des données est en panne.
    serveur([controle("duckdb", "erreur", true, "Réinstalle l'agent.")]);
    afficher();

    const riche = await screen.findByRole("button", { name: RICHE });
    await screen.findAllByText(/Réinstalle l'agent\./);
    expect((riche as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole("button", { name: SIMPLE }) as HTMLButtonElement).disabled).toBe(true);
  });
});
