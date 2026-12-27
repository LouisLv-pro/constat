import { describe, expect, it } from "vitest";
import * as miseEnPage from "./miseEnPage";

// Spec 78 : la géométrie en pixels reste dans le web, en une table de zones par `disposition`
// (aucune règle : la disposition vient de Python). Nom fixé par ce test : `ZONES_PAR_DISPOSITION`.

const DISPOSITIONS = [
  "rangee",
  "heros",
  "graphique",
  "graphique_commentaire",
  "graphique_encadres",
  "deux_graphiques",
  "pleine_largeur",
  "actions_leviers",
];

function table(): Record<string, unknown> {
  return ((miseEnPage as unknown as Record<string, unknown>).ZONES_PAR_DISPOSITION ?? {}) as Record<
    string,
    unknown
  >;
}

describe("zones par disposition (spec 78)", () => {
  // Bug attrapé : une disposition de Python sans zones dans le web (diapositive vide), ou une
  // disposition inventée par le web.
  it("a une entrée, et une seule, par disposition de la spec", () => {
    expect(Object.keys(table()).sort()).toEqual([...DISPOSITIONS].sort());
  });

  it("donne des zones non vides à chaque disposition", () => {
    for (const disposition of DISPOSITIONS) {
      const zones = table()[disposition];
      expect(zones, disposition).toBeTypeOf("object");
      expect(Object.keys(zones as object).length, disposition).toBeGreaterThan(0);
    }
  });
});
