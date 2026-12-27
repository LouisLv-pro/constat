// @vitest-environment jsdom
// Spec 107 : le flux d'un fil rouvert rejoue les fins des tours passés.
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useTourStable } from "./useTourStable";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

const monter = (rejoue: boolean) =>
  renderHook(({ enCours, rejoue }) => useTourStable(enCours, rejoue), {
    initialProps: { enCours: true, rejoue },
  });
const passer = (ms: number) => act(() => vi.advanceTimersByTime(ms));

// Bug attrapé : « Arrêter » clignote au rattachement et avale le clic.
it("au rattachement, une fin suivie d'une reprise ne se voit pas", () => {
  const { result, rerender } = monter(true);
  rerender({ enCours: false, rejoue: true });
  passer(300);
  expect(result.current).toBe(true);
  rerender({ enCours: true, rejoue: true });
  passer(2000);
  expect(result.current).toBe(true);
});

// Bug attrapé : le tour rattaché ne finit jamais à l'écran.
it("au rattachement, une fin sans reprise se voit après un instant", () => {
  const { result, rerender } = monter(true);
  rerender({ enCours: false, rejoue: true });
  passer(500);
  expect(result.current).toBe(false);
});

// Bug attrapé : la fin d'un tour lancé ici, ou un arrêt, est retardée.
it("hors rattachement, la fin se voit tout de suite", () => {
  const { result, rerender } = monter(false);
  rerender({ enCours: false, rejoue: false });
  expect(result.current).toBe(false);

  const arret = monter(true);
  arret.rerender({ enCours: false, rejoue: false });
  expect(arret.result.current).toBe(false);
});
