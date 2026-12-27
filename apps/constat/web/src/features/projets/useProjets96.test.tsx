import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { definirClient } from "@/lib/projets";
import { modifierEtatLocal } from "@/lib/etatInterface";
import { useProjets } from "./useProjets";

// @vitest-environment jsdom

type Reponse = (sortie: unknown) => void;
let ouvertures: Reponse[] = [];

function projet(nom: string) {
  return { ok: true, erreur: null, resultat: { id: "ventes", nom } };
}

beforeEach(() => {
  ouvertures = [];
  modifierEtatLocal((etat) => ({ ...etat, dernierProjet: "ventes" }));
  const wait = vi.fn((_fil: null, _assistant: string, payload?: { input?: unknown }) => {
    const { action } = payload?.input as { action: string };
    if (action === "ouvrir") return new Promise<unknown>((r) => ouvertures.push(r));
    return Promise.resolve({ ok: true, erreur: null, resultat: [] });
  });
  definirClient({ runs: { wait } });
});

afterEach(() => {
  cleanup();
  definirClient(undefined);
  modifierEtatLocal((etat) => ({ ...etat, dernierProjet: null }));
});

it("une relecture de l'ancien projet ne fait pas ignorer l'ouverture du nouveau", async () => {
  // Bug attrapé : un geste fini après un changement de projet laisse le nouveau vide, pour de bon.
  const { result } = renderHook(() => useProjets());
  await act(async () => ouvertures[0]?.(projet("ouverture")));
  await waitFor(() => expect(result.current.ouvert?.nom).toBe("ouverture"));

  const relireVentes = result.current.rafraichir;
  act(() => result.current.choisir("stocks"));
  await act(async () => {
    const relecture = relireVentes();
    ouvertures[2]?.(projet("relue"));
    await relecture;
    ouvertures[1]?.({ ok: true, erreur: null, resultat: { id: "stocks", nom: "Stocks" } });
  });
  expect(result.current.ouvert?.nom).toBe("Stocks");
});

it("garde la relecture la plus récente quand une plus ancienne arrive après (spec 96)", async () => {
  // Bug attrapé : une liste périmée, réenregistrée en entier, efface un ajout de l'agent.
  const { result } = renderHook(() => useProjets());
  await act(async () => ouvertures[0]?.(projet("ouverture")));
  await waitFor(() => expect(result.current.ouvert?.nom).toBe("ouverture"));

  await act(async () => {
    const premiere = result.current.rafraichir();
    const seconde = result.current.rafraichir();
    ouvertures[2]?.(projet("récente"));
    await seconde;
    ouvertures[1]?.(projet("ancienne"));
    await premiere;
  });
  expect(result.current.ouvert?.nom).toBe("récente");
});
