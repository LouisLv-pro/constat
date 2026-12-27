// @vitest-environment jsdom
// Spec 106 : pendant la lecture d'un fil, un sélecteur garde ce qu'il montrait, mais pas indéfiniment.
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useRenduTenu } from "./useRenduTenu";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

test("un fil pas encore lu garde le rendu précédent, puis le lâche si la lecture dure", () => {
  const precedent = { nom: "Rapide", grise: false };
  renderHook(() => useRenduTenu("essai-duree", precedent)).unmount();

  const { result } = renderHook(() => useRenduTenu("essai-duree", null));
  expect(result.current).toEqual(precedent);
  act(() => vi.advanceTimersByTime(399));
  expect(result.current).toEqual(precedent);
  act(() => vi.advanceTimersByTime(1));
  expect(result.current).toBeNull();
});

test("le fil lu montre son propre modèle, tout de suite", () => {
  renderHook(() => useRenduTenu("essai-lu", { nom: "Rapide", grise: false })).unmount();

  const { result, rerender } = renderHook(
    ({ nom }: { nom: string | null }) =>
      useRenduTenu("essai-lu", nom === null ? null : { nom, grise: true }),
    { initialProps: { nom: null as string | null } },
  );
  rerender({ nom: "Précis" });
  expect(result.current).toEqual({ nom: "Précis", grise: true });
});

test("sans rendu précédent, rien n'est gardé", () => {
  const { result } = renderHook(() => useRenduTenu("essai-premier", null));
  expect(result.current).toBeNull();
});
