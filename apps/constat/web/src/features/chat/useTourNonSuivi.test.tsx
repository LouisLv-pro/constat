// @vitest-environment jsdom
// Spec 107 : un fil rouvert dont le nouveau tour n'a pas commencé. Le SDK le croit fini.
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { definirClient, type ClientFils } from "@/lib/conversations";
import { useTourNonSuivi } from "./useTourNonSuivi";

let statut = "busy";
let next: string[] = [];
const get = vi.fn(async () => ({ thread_id: "f", updated_at: "", status: statut }));

beforeEach(() => {
  vi.useFakeTimers();
  statut = "busy";
  next = [];
  get.mockClear();
  definirClient({
    threads: { get, getState: async () => ({ values: { messages: [{ id: "h1" }] }, next }) },
  } as unknown as ClientFils);
});
afterEach(() => {
  vi.useRealTimers();
  definirClient(undefined);
});

function monter(fil: string | null = "f") {
  const reprendre = vi.fn();
  const rendu = renderHook(({ auRepos }) => useTourNonSuivi({ fil, auRepos, reprendre }), {
    initialProps: { auRepos: true },
  });
  return { ...rendu, reprendre };
}
const passer = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

// Bug attrapé : la question et sa réponse n'arrivent jamais à l'écran après un rechargement.
it("attend tant que le tour n'a pas commencé, puis rattache le fil une fois", async () => {
  const { result, reprendre } = monter();
  await passer(1000);
  expect(result.current).toBe(true);
  expect(reprendre).not.toHaveBeenCalled();
  next = ["model"];
  await passer(2000);
  expect(result.current).toBe(false);
  expect(reprendre).toHaveBeenCalledTimes(1);
});

// Bug attrapé : le tour commence et finit entre deux lectures, sa réponse reste invisible.
it("rattache aussi un tour fini pendant l'attente", async () => {
  const { reprendre } = monter();
  await passer(100);
  statut = "idle";
  await passer(2000);
  expect(reprendre).toHaveBeenCalledTimes(1);
});

// Bug attrapé : chaque fil rouvert est relu sans fin, ou un fil neuf interroge le serveur.
it("ne lit qu'une fois un fil au repos, et jamais un fil neuf", async () => {
  statut = "idle";
  const { result, reprendre } = monter();
  await passer(60_000);
  expect(get).toHaveBeenCalledTimes(1);
  expect(result.current).toBe(false);
  expect(reprendre).not.toHaveBeenCalled();
  get.mockClear();
  monter(null);
  await passer(60_000);
  expect(get).not.toHaveBeenCalled();
});

// Bug attrapé : un flux qui se dit toujours au repos fait détacher et rattacher le fil en boucle.
it("renonce après trois rattachements sans effet", async () => {
  next = ["model"];
  const { rerender, reprendre } = monter();
  for (let i = 0; i < 6; i++) {
    await passer(500);
    rerender({ auRepos: false });
    rerender({ auRepos: true });
  }
  expect(reprendre).toHaveBeenCalledTimes(3);
});
