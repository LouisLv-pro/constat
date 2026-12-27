// @vitest-environment jsdom
import { act, renderHook } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { definirClient, type ClientFils } from "@/lib/conversations";
import { useFilEnAttente, type EtatAttente } from "./useFilEnAttente";

// Un fil rouvert avant que son tour commence. Le flux ne relit un fil que s'il a été détaché puis
// rattaché (`threadId` à `null`, puis au fil) : l'état `attente` doit donc être rendu.

let statut = "busy";
let messages: unknown[] = [];
const getState = vi.fn(async () => ({ values: { messages } }));

beforeEach(() => {
  vi.useFakeTimers();
  statut = "busy";
  messages = [];
  getState.mockClear();
  definirClient({
    threads: {
      get: async () => ({ thread_id: "f", updated_at: "", status: statut }),
      getState,
    } as unknown as ClientFils["threads"],
  });
});
afterEach(() => {
  vi.useRealTimers();
  definirClient(undefined);
});

/** Les états rendus, dans l'ordre et sans répétition. */
function suivre(fil: string | null) {
  const rendus: EtatAttente[] = [];
  renderHook(() => {
    const [etat, definir] = useState<EtatAttente>("non");
    if (rendus.at(-1) !== etat) rendus.push(etat);
    // Rattaché, le fil se charge : il n'est plus lu comme vide.
    useFilEnAttente({ fil, vide: etat !== "reprise", etat, definir });
  });
  return rendus;
}
/** Par pas : `act` ne rend les états qu'à sa sortie. */
async function passer(ms: number) {
  for (let fait = 0; fait < ms; fait += 200) await act(() => vi.advanceTimersByTimeAsync(200));
}

describe("useFilEnAttente", () => {
  // Bug attrapé : l'écran reste vide pour de bon alors que le tour aboutit.
  it("attend tant que le fil est occupé, puis le rattache dès qu'il a des messages", async () => {
    const rendus = suivre("f");
    await passer(400);
    expect(rendus).toEqual(["non", "attente"]);
    messages = [{ id: "h1" }];
    await passer(600);
    expect(rendus).toEqual(["non", "attente", "reprise"]);
  });

  // Bug attrapé : le tour commence entre l'ouverture et la première lecture ; détaché et rattaché
  // dans le même rendu, le fil n'est jamais relu et l'attente ne finit pas.
  it("passe par l'attente même si le fil est lisible dès la première lecture", async () => {
    messages = [{ id: "h1" }];
    const rendus = suivre("f");
    await passer(50);
    expect(rendus).toEqual(["non", "attente", "reprise"]);
  });

  // Bug attrapé : une relecture permanente d'un fil vide, neuf, ou occupé sans fin.
  it("ne lit un fil vide qu'une fois, un fil neuf jamais, et s'arrête au bout de sa limite", async () => {
    suivre(null);
    await passer(60_000);
    expect(getState).not.toHaveBeenCalled();

    statut = "idle";
    expect(suivre("f")).toEqual(["non"]);
    await passer(60_000);
    expect(getState).toHaveBeenCalledTimes(1);

    getState.mockClear();
    statut = "busy";
    const rendus = suivre("f");
    await passer(20 * 60_000);
    expect(rendus).toEqual(["non", "attente", "non"]);
    expect(getState).toHaveBeenCalledTimes(65);
  });
});
