import { describe, expect, it } from "vitest";
import {
  documentsCharges,
  libelleOrigineCharge,
  libellePassagesCharges,
  reponseDuDernierTour,
} from "./documentsCharges";

const DOCS = [
  { id: "rapport", titre: "Rapport annuel" },
  { id: "notes", titre: "Notes" },
];

describe("documents chargés (spec 35)", () => {
  it("nomme les passages donnés au modèle, avec leur section quand elle existe", () => {
    const [rapport, notes] = documentsCharges({
      ids: ["rapport", "notes"],
      detail: [
        {
          id: "rapport",
          origine: "jev",
          probabilite: 0.9,
          passages: [
            { numero: 3, section: "Résultats" },
            { numero: 7, section: null },
          ],
        },
        {
          id: "notes",
          origine: "mention",
          probabilite: null,
          passages: [{ numero: 1, section: "" }],
        },
      ],
      documents: DOCS,
    });
    expect(rapport?.passages).toBe("passages 3 (Résultats), 7");
    expect(notes?.passages).toBe("passage 1");
  });

  it("ne dit rien des passages quand la clé manque ou est vide", () => {
    const [rapport] = documentsCharges({
      ids: ["rapport"],
      detail: [{ id: "rapport", origine: "jev", probabilite: null }],
      documents: DOCS,
    });
    expect(rapport?.passages).toBeNull();
    expect(libellePassagesCharges([])).toBeNull();
    expect(libellePassagesCharges(undefined)).toBeNull();
  });

  it("garde le titre, l'id des documents supprimés et l'origine du relevé", () => {
    const liste = documentsCharges({
      ids: ["rapport", "disparu"],
      detail: [{ id: "rapport", origine: "mention", probabilite: null }],
      documents: DOCS,
    });
    expect(liste.map((d) => d.titre)).toEqual(["Rapport annuel", "disparu"]);
    expect(liste[0]?.origine).toBe("cité par toi");
    expect(liste[1]?.origine).toBeNull();
    expect(libelleOrigineCharge("autre")).toBeNull();
  });

  it("prend les ids du relevé quand l'état n'en donne pas", () => {
    const liste = documentsCharges({
      ids: undefined,
      detail: [{ id: "notes", origine: "jev", probabilite: 0.7 }],
      documents: DOCS,
    });
    expect(liste.map((d) => d.id)).toEqual(["notes"]);
  });

  it("n'affiche l'étape que sous la réponse du dernier tour", () => {
    // Début du 3e tour : 3 messages humains, la dernière réponse est celle du tour 1 (rang 1).
    expect(reponseDuDernierTour(1, 3)).toBe(false);
    expect(reponseDuDernierTour(2, 3)).toBe(true);
    expect(reponseDuDernierTour(0, 1)).toBe(true);
    expect(reponseDuDernierTour(-1, 0)).toBe(false);
  });
});
