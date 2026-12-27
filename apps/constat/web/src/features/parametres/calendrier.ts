// Spec 50, partie 1 : calendrier du projet (mois de début d'exercice, début de semaine).
// Fonctions pures ; les règles de validation restent celles du serveur (`periodes.valider`).
import type { Calendrier } from "@/lib/projets";

export const CALENDRIER_PAR_DEFAUT: Calendrier = { debut_exercice_mois: 1, debut_semaine: "lundi" };

export const NOMS_MOIS = [
  "janvier",
  "février",
  "mars",
  "avril",
  "mai",
  "juin",
  "juillet",
  "août",
  "septembre",
  "octobre",
  "novembre",
  "décembre",
] as const;

export const DEBUTS_SEMAINE: { valeur: Calendrier["debut_semaine"]; libelle: string }[] = [
  { valeur: "lundi", libelle: "lundi" },
  { valeur: "dimanche", libelle: "dimanche" },
];

/** Nom du mois (1 à 12) ; chaîne vide hors plage. */
export function nomDuMois(mois: number): string {
  return NOMS_MOIS[mois - 1] ?? "";
}

/** Calendrier du projet ouvert ; absent ou illisible : le défaut (janvier, lundi). */
export function lireCalendrier(valeur: Partial<Calendrier> | null | undefined): Calendrier {
  const mois = valeur?.debut_exercice_mois;
  const semaine = valeur?.debut_semaine;
  return {
    debut_exercice_mois:
      typeof mois === "number" && Number.isInteger(mois) && mois >= 1 && mois <= 12
        ? mois
        : CALENDRIER_PAR_DEFAUT.debut_exercice_mois,
    debut_semaine:
      semaine === "lundi" || semaine === "dimanche" ? semaine : CALENDRIER_PAR_DEFAUT.debut_semaine,
  };
}

export function calendrierModifie(initial: Calendrier, brouillon: Calendrier): boolean {
  return (
    initial.debut_exercice_mois !== brouillon.debut_exercice_mois ||
    initial.debut_semaine !== brouillon.debut_semaine
  );
}

/** Dit l'effet du réglage : « L'exercice commence en juillet et finit fin juin. » */
export function phraseExercice(mois: number): string {
  const debut = nomDuMois(mois);
  if (!debut) return "";
  return `L'exercice commence en ${debut} et finit fin ${nomDuMois(mois === 1 ? 12 : mois - 1)}.`;
}
