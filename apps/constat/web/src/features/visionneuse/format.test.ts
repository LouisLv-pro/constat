import { describe, expect, it } from "vitest";
import {
  SEUIL_COMPACT,
  aFormeDeNombre,
  colonnesNumeriques,
  formaterNombre,
  formaterValeur,
  libelleCategorie,
  uniteCommune,
  uniteDe,
} from "./format";
import type { Encodage } from "./types";

const FINE = " ";
const INSECABLE = " ";

function encodage(partiel: Partial<Encodage> = {}): Encodage {
  return { categorie: "ville", valeurs: ["ca"], serie: null, unites: { ca: "€" }, ...partiel };
}

describe("formatage des nombres en français", () => {
  it("groupe les milliers par une espace fine et met une virgule décimale", () => {
    expect(formaterNombre(1234567)).toBe(`1${FINE}234${FINE}567`);
    expect(formaterNombre(12.345)).toBe("12,3");
    expect(formaterNombre(0.4567)).toBe("0,46");
  });

  it("passe en notation compacte au-delà du seuil demandé", () => {
    expect(formaterNombre(1_240_000, { compactDes: SEUIL_COMPACT })).toBe(`1,2${INSECABLE}M`);
    expect(formaterNombre(48_500, { compactDes: SEUIL_COMPACT })).toBe(`48,5${INSECABLE}k`);
    expect(formaterNombre(9_999, { compactDes: SEUIL_COMPACT })).toBe(`9${FINE}999`);
  });

  it("affiche le signe d'une contribution, jamais sur zéro", () => {
    expect(formaterNombre(12, { signe: true })).toBe("+12");
    expect(formaterNombre(-3.5, { signe: true })).toMatch(/^[-−]3,5$/);
    expect(formaterNombre(0, { signe: true })).toBe("0");
  });

  // Règle changée (spec 55, relecture) : `null` veut dire « absent » (tiret), pas « masqué » (•••).
  it("rend une valeur absente (null) en tiret demi-cadratin, sans unité", () => {
    expect(formaterNombre(null)).toBe("–");
    expect(formaterValeur(null, "€")).toBe("–");
    expect(formaterValeur(null, "%")).toBe("–");
    expect(formaterNombre(null)).not.toBe("•••");
  });

  it("garde deux chiffres significatifs sous 1 et au plus deux décimales ensuite", () => {
    expect(formaterNombre(0.0035)).toBe("0,0035");
    expect(formaterNombre(0.118)).toBe("0,12");
    expect(formaterNombre(0.5)).toBe("0,5");
    expect(formaterNombre(0)).toBe("0");
    expect(formaterNombre(-0.0035)).toMatch(/^[-−]0,0035$/);
    expect(formaterNombre(3.256)).toBe("3,26");
    expect(formaterValeur(0.0035, "s")).toBe(`0,0035${INSECABLE}s`);
  });

  it("accole l'unité : espace fine avant %, insécable avant les autres", () => {
    expect(formaterValeur(12.5, "%")).toBe(`12,5${FINE}%`);
    expect(formaterValeur(1234, "€")).toBe(`1${FINE}234${INSECABLE}€`);
    expect(formaterValeur(3.25, "jours")).toBe(`3,25${INSECABLE}jours`);
    expect(formaterValeur(3, null)).toBe("3");
  });
});

describe("unité d'une série", () => {
  it("sans pivot, la série i prend l'unité de la colonne valeurs[i], quel que soit son nom", () => {
    const groupees = encodage({
      valeurs: ["marge_2025", "ca_2026"],
      unites: { marge_2025: "%", ca_2026: "€" },
    });
    expect(uniteDe(groupees, 0, "2025")).toBe("%");
    expect(uniteDe(groupees, 1, "2026")).toBe("€");
    expect(uniteDe(groupees, 2, "inconnue")).toBeNull();
  });

  it("avec pivot, chaque série prend l'unité de l'unique colonne de valeurs", () => {
    const pivotee = encodage({ serie: "canal", valeurs: ["ca"] });
    expect(uniteDe(pivotee, 0, "Magasins")).toBe("€");
    expect(uniteDe(pivotee, 3, "Web")).toBe("€");
  });

  it("n'annonce une unité d'axe que si toutes les séries la partagent", () => {
    const groupees = encodage({ valeurs: ["ca", "marge"], unites: { ca: "€", marge: "%" } });
    expect(uniteCommune(groupees, ["ca", "marge"])).toBeNull();
    expect(
      uniteCommune(encodage({ valeurs: ["a", "b"], unites: { a: "€", b: "€" } }), ["a", "b"]),
    ).toBe("€");
  });
});

describe("libellé d'une période", () => {
  it("rend un mois, un jour, un trimestre ou un semestre lisibles, et laisse le reste intact", () => {
    expect(libelleCategorie("2026-03")).toBe("mars 2026");
    expect(libelleCategorie("2025-01")).toBe("janv. 2025");
    expect(libelleCategorie("2026-03-14")).toBe("14 mars 2026");
    expect(libelleCategorie("2026-T1")).toBe("T1 2026");
    expect(libelleCategorie("2026-S2")).toBe("S2 2026");
    expect(libelleCategorie("2026-13")).toBe("2026-13");
    expect(libelleCategorie("Lyon")).toBe("Lyon");
  });
});

describe("cellules de tableau", () => {
  it("reconnaît la forme d'un nombre pour l'alignement, pas un texte", () => {
    expect(aFormeDeNombre("1234.5")).toBe(true);
    expect(aFormeDeNombre("-12,5 %")).toBe(true);
    expect(aFormeDeNombre("Lyon")).toBe(false);
    expect(aFormeDeNombre("•••")).toBe(false);
    // Nombres déjà formatés en français par le serveur.
    expect(aFormeDeNombre(`2${FINE}184${FINE}300`)).toBe(true);
    expect(aFormeDeNombre(`1${INSECABLE}234,56`)).toBe(true);
    expect(aFormeDeNombre(`−2${FINE}184`)).toBe(true);
    expect(aFormeDeNombre(`-12,5${INSECABLE}%`)).toBe(true);
    expect(aFormeDeNombre("12%")).toBe(true);
    expect(aFormeDeNombre("75008 Paris")).toBe(false);
    expect(aFormeDeNombre("2026-03")).toBe(false);
  });
});

describe("alignement des colonnes d'un tableau", () => {
  it("décide sur les cellules non masquées, une colonne entièrement masquée va à gauche", () => {
    const lignes = [
      ["Lyon", "12", "•••", "•••"],
      ["Paris", "•••", "Nord", "•••"],
      ["Nice", "7,5", "•••", "•••"],
    ];
    expect(colonnesNumeriques(4, lignes)).toEqual([false, true, false, false]);
  });

  it("n'aligne pas à droite une colonne sans ligne", () => {
    expect(colonnesNumeriques(2, [])).toEqual([false, false]);
  });
});
