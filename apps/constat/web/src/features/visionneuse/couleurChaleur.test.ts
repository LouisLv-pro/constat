import { describe, expect, it } from "vitest";
import * as graphiques from "./graphiques";

// Spec 77 : la couleur d'une case de la carte de chaleur. Python donne `min` et `max` ; le web
// colore. Échelle séquentielle quand la mesure ne change pas de signe, divergente autour de zéro
// sinon. Forme fixée par ce test (la spec ne la nomme pas) : `couleurChaleur(valeur, min, max)`,
// exportée de `graphiques.ts`, rend une couleur CSS. Les jetons ne sont pas fixés : le test
// compare les couleurs entre elles.

type CouleurChaleur = (valeur: number, min: number, max: number) => string;

function couleur(valeur: number, min: number, max: number): string {
  const f = (graphiques as unknown as { couleurChaleur?: CouleurChaleur }).couleurChaleur;
  expect(f, "couleurChaleur exportée de graphiques.ts").toBeTypeOf("function");
  const c = (f as CouleurChaleur)(valeur, min, max);
  expect(c).toBeTypeOf("string");
  expect(c.trim()).not.toBe("");
  return c;
}

describe("couleur d'une case de la carte de chaleur", () => {
  // Bug attrapé : toutes les cases de la même couleur (échelle écrasée), ou bornes inversées.
  it("distingue les deux bornes d'une échelle séquentielle", () => {
    expect(couleur(0, 0, 40)).not.toBe(couleur(40, 0, 40));
    expect(couleur(5, 5, 40)).not.toBe(couleur(40, 5, 40));
  });

  // Bug attrapé : couleur calculée sur la valeur brute, pas sur sa place entre min et max.
  it("colore par la place de la valeur entre les bornes, pas par sa grandeur", () => {
    expect(couleur(5, 0, 10)).toBe(couleur(50, 0, 100));
    expect(couleur(10, 0, 10)).toBe(couleur(100, 0, 100));
  });

  // Bug attrapé : échelle séquentielle sur une mesure qui change de signe (un recul de -30
  // paraît « faible » au lieu d'opposé).
  it("donne trois couleurs distinctes au minimum, à zéro et au maximum d'une échelle divergente", () => {
    const bas = couleur(-30, -30, 30);
    const zero = couleur(0, -30, 30);
    const haut = couleur(30, -30, 30);
    expect(new Set([bas, zero, haut]).size).toBe(3);
  });

  // Bug attrapé : le neutre placé au milieu de [min, max] au lieu de zéro : sur [-10, 40], la
  // case à 15 serait neutre et la case à zéro déjà colorée.
  it("garde le neutre à zéro quand les bornes ne sont pas symétriques", () => {
    expect(couleur(0, -10, 40)).toBe(couleur(0, -30, 30));
    expect(couleur(15, -10, 40)).not.toBe(couleur(0, -10, 40));
  });

  // Bug attrapé : les deux côtés de zéro dans la même teinte.
  it("oppose les deux côtés de zéro", () => {
    expect(couleur(-20, -20, 20)).not.toBe(couleur(20, -20, 20));
    expect(couleur(-20, -20, 20)).not.toBe(couleur(20, 0, 20));
  });
});
