import { describe, expect, it } from "vitest";
import { SEUIL_COMPACT, formaterNombre, formaterValeur, type OptionsNombre } from "./format";

// Spec 86 : Python écrit `encodage.decimales` (de 0 à 3) ; le web l'applique comme
// maximumFractionDigits, en notation compacte ou non, et ne le calcule plus. Sans le champ
// (version publiée avant la spec), `decimalesPour` décide comme avant.

const INSECABLE = String.fromCharCode(0xa0);
const FINE = String.fromCharCode(0x202f);
const QUATRE_MONTANTS = [1_461_000, 1_489_000, 1_512_400, 1_538_000];

function avec(decimales: number, autres: OptionsNombre = {}): OptionsNombre {
  return { ...autres, decimales };
}

describe("decimales donné par l'encodage (spec 86)", () => {
  // Bug attrapé : les quatre barres de la Bretagne toutes à « 1,5 M ».
  it("donne quatre étiquettes distinctes aux quatre montants proches avec decimales 2", () => {
    const etiquettes = QUATRE_MONTANTS.map((v) =>
      formaterNombre(v, avec(2, { compactDes: SEUIL_COMPACT })),
    );
    expect(etiquettes).toEqual([
      `1,46${INSECABLE}M`,
      `1,49${INSECABLE}M`,
      `1,51${INSECABLE}M`,
      `1,54${INSECABLE}M`,
    ]);
    expect(new Set(etiquettes).size).toBe(4);
  });

  // Bug attrapé : `decimales` lu en notation compacte seulement, ou plafonné à 2.
  it("applique decimales 3 en notation compacte", () => {
    expect(formaterNombre(1_531_239, avec(3, { compactDes: SEUIL_COMPACT }))).toBe(
      `1,531${INSECABLE}M`,
    );
  });

  // Bug attrapé : `decimales` pris comme un nombre fixe de décimales (« 1,50 M »).
  it("n'écrit pas de zéro final : decimales est un maximum", () => {
    expect(formaterNombre(1_500_000, avec(2, { compactDes: SEUIL_COMPACT }))).toBe(
      `1,5${INSECABLE}M`,
    );
  });

  // Bug attrapé : `decimales` ignoré hors notation compacte, `decimalesPour` gardé (« 1 235 »).
  it("applique decimales hors notation compacte", () => {
    expect(formaterNombre(1234.567, avec(2))).toBe(`1${FINE}234,57`);
    expect(formaterNombre(12.7, avec(0))).toBe("13");
  });

  // Bug attrapé : `formaterValeur` qui ne transmet pas `decimales` à `formaterNombre`.
  it("passe decimales de formaterValeur au nombre, unité accolée", () => {
    expect(formaterValeur(1_461_000, "€", avec(2, { compactDes: SEUIL_COMPACT }))).toBe(
      `1,46${INSECABLE}M${INSECABLE}€`,
    );
  });
});

describe("ancien encodage sans decimales (version d'avant la spec 86)", () => {
  // Bug attrapé : une version publiée avant la spec qui change d'aspect à la relecture.
  it("formate comme avant : une décimale en notation compacte", () => {
    const etiquettes = QUATRE_MONTANTS.map((v) => formaterNombre(v, { compactDes: SEUIL_COMPACT }));
    expect(etiquettes).toEqual(Array(4).fill(`1,5${INSECABLE}M`));
  });

  // Bug attrapé : un défaut de `decimales` (0 ou 3) appliqué quand le champ manque.
  it("garde decimalesPour hors notation compacte", () => {
    expect(formaterNombre(1234.567)).toBe(`1${FINE}235`);
    expect(formaterNombre(12.345)).toBe("12,3");
    expect(formaterNombre(0.0035)).toBe("0,0035");
  });
});
