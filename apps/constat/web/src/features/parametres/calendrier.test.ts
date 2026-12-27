import { describe, expect, it } from "vitest";
import {
  CALENDRIER_PAR_DEFAUT,
  calendrierModifie,
  lireCalendrier,
  nomDuMois,
  phraseExercice,
} from "./calendrier";

describe("lireCalendrier", () => {
  // Bug attrapé : un projet sans calendrier ouvre le bloc avec un mois vide ou undefined.
  it("rend le défaut (janvier, lundi) quand le projet n'a pas de calendrier", () => {
    expect(lireCalendrier(undefined)).toEqual({ debut_exercice_mois: 1, debut_semaine: "lundi" });
    expect(lireCalendrier(null)).toEqual(CALENDRIER_PAR_DEFAUT);
  });

  // Bug attrapé : un mois hors plage ou une semaine inconnue du serveur casse le sélecteur.
  it("ramène une valeur illisible au défaut, champ par champ", () => {
    expect(lireCalendrier({ debut_exercice_mois: 13, debut_semaine: "dimanche" })).toEqual({
      debut_exercice_mois: 1,
      debut_semaine: "dimanche",
    });
    expect(lireCalendrier({ debut_exercice_mois: 7, debut_semaine: "mardi" as "lundi" })).toEqual({
      debut_exercice_mois: 7,
      debut_semaine: "lundi",
    });
  });
});

describe("calendrierModifie", () => {
  // Bug attrapé : le brouillon n'est pas vu comme modifié quand seul le début de semaine change.
  it("est vrai dès qu'un des deux réglages diffère", () => {
    const base = { debut_exercice_mois: 7, debut_semaine: "lundi" } as const;
    expect(calendrierModifie(base, { ...base })).toBe(false);
    expect(calendrierModifie(base, { ...base, debut_semaine: "dimanche" })).toBe(true);
    expect(calendrierModifie(base, { ...base, debut_exercice_mois: 9 })).toBe(true);
  });
});

describe("nomDuMois et phraseExercice", () => {
  // Bug attrapé : décalage d'un mois (index 0 pour janvier).
  it("nomme les mois de 1 à 12 et rien en dehors", () => {
    expect(nomDuMois(1)).toBe("janvier");
    expect(nomDuMois(12)).toBe("décembre");
    expect(nomDuMois(0)).toBe("");
    expect(nomDuMois(13)).toBe("");
  });

  it("dit où finit l'exercice, y compris pour janvier", () => {
    expect(phraseExercice(7)).toBe("L'exercice commence en juillet et finit fin juin.");
    expect(phraseExercice(1)).toBe("L'exercice commence en janvier et finit fin décembre.");
    expect(phraseExercice(0)).toBe("");
  });
});
