import { describe, expect, it } from "vitest";
import { HAUTEUR_DIAPO, bandeBas, zonesPreuve } from "./miseEnPage";

// Spec 87 : la zone du graphique garde 55 % de la diapositive, commentaire en bande compris.
describe("zone du graphique sous un commentaire en bande (spec 87)", () => {
  // 55 % de 720 px, arrondi au pixel (0,55 × 720 vaut 396 aux erreurs de flottant près).
  const minimum = Math.round(0.55 * HAUTEUR_DIAPO);

  it("sans sous-titre, deux graphiques et un commentaire gardent 396 px", () => {
    // Bug attrapé : bande de commentaire trop haute qui ramène le graphique sous 55 %.
    expect(zonesPreuve(2, true, false).hauteur).toBeGreaterThanOrEqual(minimum);
  });

  it("avec sous-titre, la bande n'a qu'une ligne et le graphique garde 396 px", () => {
    // Bug attrapé : le sous-titre et une bande de deux lignes laissent 364 px (50 %).
    expect(bandeBas(true).lignes).toBe(1);
    expect(zonesPreuve(2, true, true).hauteur).toBeGreaterThanOrEqual(minimum);
  });
});
