import { describe, expect, it } from "vitest";
import { nombreReserves } from "./preuves";
import { alertesVersion, reservesAChercher, type FicheVersion } from "./versions";

// Spec 74, relecture croisée : la fiche légère du fil n'a pas `reserves` (à lire avec les
// preuves) ; une réserve d'annexe s'affiche sans compter.

const ANNEXE = {
  code: "JOINTURE_DEMULTIPLIE",
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "la jointure répète des lignes",
  analyse: "ca-joint",
  diapositives: [{ chemin: "sections[0].diapositives[2]", annexe: true }],
  chiffres: [],
};
const fiche: FicheVersion = {
  support: "bilan",
  version: 1,
  titre: "Bilan",
  diapositives: 3,
  avertissements: [],
  reserves: [ANNEXE],
};

describe("réserves à la lecture", () => {
  // Bug attrapé : la fiche du fil (sans `reserves`) n'est jamais complétée : bloc absent, badge
  // « À vérifier » sans compte.
  it("demande les preuves quand la fiche n'a pas de clé reserves", () => {
    expect(reservesAChercher({})).toBe(true);
    expect(reservesAChercher({ reserves: [] })).toBe(false);
  });

  // Bug attrapé : une réserve d'annexe est cachée du bloc, ou comptée au badge.
  it("affiche la réserve d'annexe sans la compter", () => {
    expect(alertesVersion([fiche], 1).reserves).toEqual([ANNEXE]);
    expect(nombreReserves(fiche)).toBe(0);
  });
});
