import { describe, expect, it } from "vitest";
import {
  HAUTEUR_CORPS,
  HAUTEUR_DIAPO,
  LARGEUR_DIAPO,
  LARGEUR_UTILE,
  TABLEAU,
  coupeTableau,
  echelle,
  zonesPreuve,
} from "./miseEnPage";

describe("mise à l'échelle d'une diapositive", () => {
  it("fait tenir la diapositive 16:9 dans le conteneur sans la déformer", () => {
    expect(echelle(LARGEUR_DIAPO, HAUTEUR_DIAPO)).toBe(1);
    expect(echelle(640, 1000)).toBe(0.5); // limitée par la largeur
    expect(echelle(4000, 360)).toBe(0.5); // limitée par la hauteur
  });

  it("rend 0 pour un conteneur pas encore mesuré", () => {
    expect(echelle(0, 400)).toBe(0);
    expect(echelle(Number.NaN, 400)).toBe(0);
  });
});

describe("zones d'une preuve", () => {
  it("un graphique avec commentaire : le commentaire en colonne, le graphique garde toute la hauteur", () => {
    const z = zonesPreuve(1, true);
    expect(z.commentaire).toBe("cote");
    expect(z.hauteur).toBe(HAUTEUR_CORPS);
    expect(z.largeur).toBeLessThan(LARGEUR_UTILE);
    expect(z.hauteurDessin).toBeLessThan(z.hauteur);
  });

  it("sans commentaire, le graphique prend toute la largeur", () => {
    expect(zonesPreuve(1, false).largeur).toBe(LARGEUR_UTILE);
  });

  it("deux graphiques : côte à côte, même taille, commentaire en bande dessous", () => {
    const z = zonesPreuve(2, true);
    expect(z.commentaire).toBe("bas");
    expect(z.largeur * 2).toBeLessThan(LARGEUR_UTILE);
    expect(z.hauteur).toBeLessThan(HAUTEUR_CORPS);
  });

  it("garde des tailles entières et positives", () => {
    for (const [n, c] of [
      [1, true],
      [1, false],
      [2, true],
      [2, false],
    ] as const) {
      const z = zonesPreuve(n, c);
      expect(Number.isInteger(z.largeur)).toBe(true);
      expect(z.hauteurDessin).toBeGreaterThan(200);
    }
  });
});

describe("coupe d'un tableau dans une diapositive", () => {
  const hauteur = TABLEAU.entete + 10 * TABLEAU.ligne;

  it("montre toutes les lignes qui tiennent, sans note", () => {
    expect(coupeTableau(10, 0, hauteur)).toEqual({ visibles: 10, nonAffichees: 0 });
  });

  it("réserve une ligne de note et compte les lignes coupées ici et par Python", () => {
    expect(coupeTableau(30, 0, hauteur)).toEqual({ visibles: 9, nonAffichees: 21 });
    expect(coupeTableau(5, 12, hauteur)).toEqual({ visibles: 5, nonAffichees: 12 });
  });
});
