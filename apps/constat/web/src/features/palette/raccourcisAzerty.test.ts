import { describe, expect, it } from "vitest";
import { correspondRaccourci, type ToucheClavier } from "./raccourcis";

function touche(suite: Partial<ToucheClavier>): ToucheClavier {
  return {
    key: "",
    metaKey: true,
    ctrlKey: false,
    altKey: false,
    shiftKey: false,
    ...suite,
  };
}

describe("raccourcis par touche physique (AZERTY sur Mac)", () => {
  it("reconnaît ⌘[ et ⌘] par la touche physique, sans Option ni Maj", () => {
    // AZERTY : la touche à la place de `[` produit `^` (touche morte).
    expect(correspondRaccourci("Mod+[", touche({ key: "Dead", code: "BracketLeft" }), true)).toBe(
      true,
    );
    expect(correspondRaccourci("Mod+]", touche({ key: "$", code: "BracketRight" }), true)).toBe(
      true,
    );
  });

  it("reconnaît ⌘\\ par la touche physique", () => {
    expect(correspondRaccourci("Mod+\\", touche({ key: "*", code: "Backslash" }), true)).toBe(true);
  });

  it("ne confond pas ⌘[ avec ⌘] ni avec une autre touche", () => {
    expect(correspondRaccourci("Mod+[", touche({ key: "$", code: "BracketRight" }), true)).toBe(
      false,
    );
    expect(correspondRaccourci("Mod+[", touche({ key: "a", code: "KeyQ" }), true)).toBe(false);
  });

  it("refuse la touche physique avec Maj : ce n'est pas ⌘[", () => {
    expect(
      correspondRaccourci("Mod+[", touche({ key: "{", code: "BracketLeft", shiftKey: true }), true),
    ).toBe(false);
  });

  it("garde la reconnaissance par caractère en QWERTY", () => {
    expect(correspondRaccourci("Mod+[", touche({ key: "[" }), true)).toBe(true);
  });

  it("⌘. fonctionne avec Maj (AZERTY : Maj + point-virgule)", () => {
    expect(correspondRaccourci("Mod+.", touche({ key: ".", shiftKey: true }), true)).toBe(true);
    expect(correspondRaccourci("Mod+.", touche({ key: "." }), true)).toBe(true);
  });
});
