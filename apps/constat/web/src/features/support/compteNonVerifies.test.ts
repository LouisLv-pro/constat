import { describe, expect, it } from "vitest";
import { libelleConfiance, type FicheConfiance } from "./preuves";
import { alertesVersion } from "./versions";

// Décision 0006 : un chiffre saisi à la main est signalé une fois, avec le même compte partout.

describe("chiffres non vérifiés d'une version", () => {
  // Bug attrapé : le titre saisi est repris par la synthèse, donc absent de deux preuves ; le badge
  // disait 2 et le bloc « Réserves » 1.
  it("le badge et les réserves comptent le chiffre saisi, pas sa reprise dans la synthèse", () => {
    const absent = { nombre: "999 111", etat: "absent" as const };
    const fiche: FicheConfiance = {
      confiance: "non_verifie",
      preuves: [
        { chemin: "sections[0].diapositives[0].titre", nombres: [absent] },
        { chemin: "synthese.points[0]", nombres: [absent] },
      ],
      textes_non_verifies: [{ nombres: ["999 111"] }],
    };
    const { nonVerifies } = alertesVersion(
      [
        {
          support: "ventes",
          version: 2,
          titre: "Ventes",
          diapositives: 9,
          avertissements: [],
          confiance: "non_verifie",
          textes_non_verifies: [
            { chemin: "sections[0].diapositives[0].titre", nombres: ["999 111"] },
          ],
        },
      ],
      2,
    );

    expect(nonVerifies).toBe("1 chiffre non vérifié");
    expect(libelleConfiance(fiche)).toBe(nonVerifies);
  });
});
