import { describe, expect, it } from "vitest";
import { viderQuitteRecherche } from "./liste";

// Spec 46 : un champ de filtre vidé revient à la liste, il ne garde pas la recherche dans les messages.

describe("viderQuitteRecherche", () => {
  it("quitte la recherche quand le champ est vide", () => {
    expect(viderQuitteRecherche("")).toBe(true);
  });

  it("quitte la recherche quand le champ ne contient que des espaces", () => {
    expect(viderQuitteRecherche("   ")).toBe(true);
  });

  it("garde la recherche tant que le champ contient du texte", () => {
    expect(viderQuitteRecherche("vent")).toBe(false);
  });

  // Bug attrapé : les résultats de « final » restent affichés sous un champ qui dit « palette ».
  it("quitte la recherche quand le texte n'est plus celui qui a été cherché", () => {
    expect(viderQuitteRecherche("palette", "final")).toBe(true);
    expect(viderQuitteRecherche("final ", "final")).toBe(false);
  });
});
