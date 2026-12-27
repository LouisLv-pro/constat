import { describe, expect, it } from "vitest";
import { libelleComposition } from "./compositions";

// Spec 57 : les quatre compositions de plus ont leur libellé dans le menu de composition.

describe("libellés des compositions de la spec 57", () => {
  it("nomme chaque composition nouvelle en français", () => {
    expect(libelleComposition("kpi_tendance")).toBe("Indicateur et tendance");
    expect(libelleComposition("barres_courbe")).toBe("Barres et courbe");
    expect(libelleComposition("cascade")).toBe("Cascade");
    expect(libelleComposition("realise_objectif")).toBe("Réalisé et objectif");
  });
});
