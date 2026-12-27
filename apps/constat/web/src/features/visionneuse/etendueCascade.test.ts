import { describe, expect, it } from "vitest";
import { etendueCascade, graduationsCoupees, positionsCascade } from "./graphiques";
import type { DonneesCascade } from "./types";

// Étendue de l'axe d'une cascade : de zéro quand l'écart est large, coupée sinon.

function cascade(
  depart: number | null,
  etapes: (number | null)[],
  arrivee: number | null,
): DonneesCascade {
  return {
    depart: { libelle: "A", valeur: depart },
    etapes: etapes.map((valeur, i) => ({ categorie: `Poste ${i + 1}`, valeur })),
    arrivee: { libelle: "B", valeur: arrivee },
  };
}

const etendue = (...args: Parameters<typeof cascade>) =>
  etendueCascade(positionsCascade(cascade(...args)));

describe("étendue de l'axe d'une cascade", () => {
  it("part de zéro quand l'étendue des cumuls fait au moins le quart du plus grand total", () => {
    expect(etendue(1000, [150, 100], 1400)).toEqual({ min: 0, max: 1400, coupe: false });
    // Exactement 25 % du plus grand total : pas de coupe.
    expect(etendue(1200, [400], 1600)).toMatchObject({ min: 0, coupe: false });
    // Juste sous : coupe.
    expect(etendue(1200, [390], 1590).coupe).toBe(true);
  });

  it("coupe l'axe sur une borne ronde quand l'écart est étroit devant les totaux", () => {
    const e = etendue(9414, [267, 97, 72, -66, 53, 36], 9873);
    expect(e.coupe).toBe(true);
    expect(e.min).toBeGreaterThan(0);
    expect(e.min).toBeLessThan(9414);
    expect(e.max).toBeGreaterThanOrEqual(9873);
    // Borne ronde : la première graduation est la borne basse, la dernière la borne haute.
    const ticks = graduationsCoupees(e.min, e.max);
    expect(ticks[0]).toBe(e.min);
    expect(ticks.at(-1)).toBe(e.max);
    expect(ticks.length).toBeGreaterThanOrEqual(3);
    expect(ticks.length).toBeLessThanOrEqual(7);
    expect(e.min % 100).toBe(0);
  });

  it("donne aux étapes environ les deux tiers de la hauteur et au moins un quart aux totaux", () => {
    const cas: [number, number[], number][] = [
      [9414, [267, 97, 72, -66, 53, 36], 9873],
      [1_000_000, [20_000, -5_000, 12_000], 1_027_000],
      [48, [1.2, 0.8, -0.5], 49.5],
      [250_000, [3_100], 253_100],
    ];
    for (const [d, etapes, a] of cas) {
      const barres = positionsCascade(cascade(d, etapes, a));
      const e = etendueCascade(barres);
      expect(e.coupe).toBe(true);
      const niveaux = barres.flatMap((b) => (b.total ? [b.fin] : [b.bas, b.haut]));
      const hauteur = e.max - e.min;
      const partEtapes = (Math.max(...niveaux) - Math.min(...niveaux)) / hauteur;
      expect(partEtapes).toBeGreaterThanOrEqual(0.5);
      expect(partEtapes).toBeLessThanOrEqual(0.8);
      expect((Math.min(d, a) - e.min) / hauteur).toBeGreaterThanOrEqual(0.25);
      expect(Math.min(...niveaux)).toBeGreaterThan(e.min);
      expect(Math.max(...niveaux)).toBeLessThanOrEqual(e.max);
    }
  });

  it("ne coupe jamais l'axe quand un total est négatif ou nul", () => {
    expect(etendue(-4000, [10], -3990)).toMatchObject({ max: 0, coupe: false });
    expect(etendue(0, [5], 5)).toMatchObject({ min: 0, coupe: false });
    expect(etendue(5000, [-10], 0)).toMatchObject({ min: 0, coupe: false });
  });

  it("ne coupe pas quand un cumul passe sous zéro", () => {
    const e = etendue(100, [-150, 160], 110);
    expect(e).toEqual({ min: -50, max: 110, coupe: false });
  });

  it("coupe de la même façon une cascade descendante", () => {
    const montante = etendue(9414, [267, 97, 72, -66, 53, 36], 9873);
    const descendante = etendue(9873, [-267, -97, -72, 66, -53, -36], 9414);
    expect(descendante.coupe).toBe(true);
    expect(descendante.min).toBeGreaterThan(0);
    expect(descendante.min).toBeLessThan(9414);
    expect(descendante.max).toBe(montante.max);
  });

  it("coupe aussi avec une seule étape", () => {
    const e = etendue(5000, [100], 5100);
    expect(e.coupe).toBe(true);
    expect(e.min).toBeGreaterThan(0);
    expect(e.min).toBeLessThan(5000);
    expect(e.max).toBeGreaterThanOrEqual(5100);
  });

  it("traite une étape absente comme plate, sans élargir l'étendue", () => {
    const avec = etendue(9414, [267, null, 97], 9778);
    const sans = etendue(9414, [267, 0, 97], 9778);
    expect(avec).toEqual(sans);
    expect(avec.coupe).toBe(true);
  });

  it("part de zéro quand tout est plat ou sans étape", () => {
    expect(etendue(100, [], 100)).toEqual({ min: 0, max: 100, coupe: false });
    expect(etendue(100, [null], 100)).toEqual({ min: 0, max: 100, coupe: false });
  });

  it("part de zéro quand un total absent vaut zéro dans le dessin", () => {
    expect(etendue(null, [5], 5)).toMatchObject({ min: 0, coupe: false });
  });
});
