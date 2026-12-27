import { describe, expect, it } from "vitest";
import { LONGUEUR_TITRE } from "@/lib/conversations";
import {
  annonceBandeau,
  bandeauRelais,
  constatBandeau,
  idsDeFilsAChercher,
  poursuivreDesactive,
  seuilDuRelais,
  suiteExistante,
  titreDeSuite,
} from "./compaction";

describe("titre d'un fil neuf (spec 54)", () => {
  it("n'empile pas les « Suite de »", () => {
    expect(titreDeSuite("Bilan T3")).toBe("Suite de Bilan T3");
    expect(titreDeSuite("Suite de Bilan T3")).toBe("Suite de Bilan T3");
    expect(titreDeSuite("suite de  Suite de Bilan T3")).toBe("Suite de Bilan T3");
  });

  it("coupe le titre à la longueur des titres de conversation", () => {
    const titre = titreDeSuite("x".repeat(200));
    expect(titre.length).toBeLessThanOrEqual(LONGUEUR_TITRE);
    expect(titre.startsWith("Suite de x")).toBe(true);
    expect(titre.endsWith("…")).toBe(true);
  });

  it("garde un titre de repli pour un fil sans titre", () => {
    expect(titreDeSuite("  ")).toBe("Suite d'une conversation");
    expect(titreDeSuite("Suite de ")).toBe("Suite d'une conversation");
  });
});

describe("seuil du relais lu dans le catalogue (spec 54)", () => {
  it("prend le seuil du serveur, sinon 60 000", () => {
    expect(seuilDuRelais(30_000)).toBe(30_000);
    expect(seuilDuRelais(undefined)).toBe(60_000);
    expect(seuilDuRelais(0)).toBe(60_000);
    expect(seuilDuRelais("abc")).toBe(60_000);
  });

  it("propose le relais au seuil du serveur et pas au seuil par défaut", () => {
    const etat = { tailleContexte: 40_000, tokens: 0 };
    expect(bandeauRelais({ ...etat, seuilRelais: seuilDuRelais(30_000) })?.motif).toBe("contexte");
    expect(bandeauRelais({ ...etat, seuilRelais: seuilDuRelais(undefined) })).toBeNull();
  });
});

describe("bandeau de relais (spec 54)", () => {
  it("garde « Poursuivre » inactif pendant un tour ou une préparation", () => {
    expect(poursuivreDesactive({ tourEnCours: true, relaisEnCours: false })).toBe(true);
    expect(poursuivreDesactive({ tourEnCours: false, relaisEnCours: true })).toBe(true);
    expect(poursuivreDesactive({ tourEnCours: false, relaisEnCours: false })).toBe(false);
  });

  it("ne répète pas le message d'arrêt du serveur quand le budget est atteint", () => {
    expect(constatBandeau("budget_atteint")).toBe("Budget atteint.");
    expect(constatBandeau("budget_atteint")).not.toMatch(/Poursuis dans une nouvelle/);
    expect(constatBandeau("contexte")).toBe("Cette conversation devient longue.");
  });

  it("annonce le bandeau par une phrase propre à son motif", () => {
    expect(annonceBandeau("contexte")).toMatch(/devient longue/);
    expect(annonceBandeau("budget_proche")).toBe(annonceBandeau("contexte"));
    expect(annonceBandeau("budget_atteint")).toMatch(/Budget .* atteint/);
  });

  it("propose d'ouvrir la suite d'un fil déjà poursuivi au lieu d'en créer une autre", () => {
    const fils = [
      { id: "b", titre: "Suite de A", suite_de: "a" },
      { id: "a", titre: "A" },
    ];
    expect(suiteExistante({ id: "a" }, fils)).toEqual({
      id: "b",
      libelle: "Poursuivie dans Suite de A",
    });
    expect(suiteExistante({ id: "b", suite_de: "a" }, fils)).toBeNull();
  });
});

describe("fils à lire hors de la première page (spec 54)", () => {
  const page = [{ id: "c", suiteDe: "b" }];

  it("lit le fil courant absent de la liste, puis son fil d'origine", () => {
    expect(idsDeFilsAChercher("z", page, {})).toEqual(["z"]);
    expect(idsDeFilsAChercher("c", page, {})).toEqual(["b"]);
    expect(idsDeFilsAChercher("z", page, { z: { suiteDe: "y" } })).toEqual(["y"]);
  });

  it("ne relit pas un fil déjà lu, même quand la lecture a échoué", () => {
    expect(idsDeFilsAChercher("c", page, { b: { suiteDe: undefined } })).toEqual([]);
    expect(idsDeFilsAChercher("c", page, { b: null })).toEqual([]);
    expect(idsDeFilsAChercher(null, page, {})).toEqual([]);
  });
});
