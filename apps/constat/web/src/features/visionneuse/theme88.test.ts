import { describe, expect, it } from "vitest";
import { PILE_SANS, variablesDeMarque } from "./theme";
import type { Marque } from "./types";

// Spec 88 : seule une police du jeu embarqué passe devant la pile de DESIGN.md ; une police de
// marque hors du jeu retombe sur Geist (`PILE_SANS` seule), au lieu d'un nom que le navigateur
// ne saurait pas charger.

function marque(polices: Marque["polices"]): Marque {
  return { nom: "Orvane", sombre: false, couleurs: {}, polices, series: [], logo: null };
}

describe("variablesDeMarque et polices de la marque", () => {
  // Critère : un support dont la marque nomme Fraunces charge Fraunces pour ses titres.
  // Bug attrapé : police de titre ignorée, ou placée derrière la pile au lieu de devant.
  it("met Fraunces devant la pile pour les titres et Inter pour le texte", () => {
    const v = variablesDeMarque(marque({ heading: "Fraunces", body: "Inter" }));

    expect(v["--font-heading"]?.startsWith('"Fraunces"')).toBe(true);
    expect(v["--font-heading"]).toBe(`"Fraunces", ${PILE_SANS}`);
    expect(v["--font-sans"]).toBe(`"Inter", ${PILE_SANS}`);
  });

  // Critère : une police hors du jeu donne Geist. Bug attrapé : le nom passé tel quel au CSS
  // (rendu au hasard des polices installées sur le poste, différent à l'export).
  it("retombe sur la pile de Geist pour une police hors du jeu", () => {
    const v = variablesDeMarque(marque({ heading: "Comic Neue" }));

    expect(v["--font-heading"]).toBe(PILE_SANS);
    expect(v["--font-sans"]).toBe(PILE_SANS);
  });

  // Bug attrapé : un nom valide pour le CSS (lettres Unicode) pris pour une police disponible.
  it("retombe sur Geist pour une police au nom valide mais absente du jeu", () => {
    const v = variablesDeMarque(marque({ heading: "Söhne", body: "Söhne" }));

    expect(v["--font-heading"]).toBe(PILE_SANS);
    expect(v["--font-sans"]).toBe(PILE_SANS);
  });

  // Bug attrapé : le corps hors du jeu passé au CSS parce que le titre, lui, est disponible.
  it("garde Fraunces pour les titres quand le texte est hors du jeu", () => {
    const v = variablesDeMarque(marque({ heading: "Fraunces", body: "Comic Neue" }));

    expect(v["--font-heading"]).toBe(`"Fraunces", ${PILE_SANS}`);
    expect(v["--font-sans"]?.includes("Comic Neue")).toBe(false);
  });
});
