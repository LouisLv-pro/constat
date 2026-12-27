// Spec 47 et 55 : comparaison de deux versions d'un support. Logique pure : liste des différences
// cliquables, diapositive d'une différence et analyses changées. Les deux diaporamas partagent un
// chemin de diapositive ; chacun l'affiche, ou son plus proche parent (`cheminCorrespondant`).
import { diapositiveDuTexte } from "@/features/visionneuse/textes";
import type { Diapositive } from "@/features/visionneuse/types";
import { libelleChamp } from "./edition";

export type EtatTexte = "inchange" | "modifie" | "ajoute" | "retire";

export interface DiffTexte {
  chemin: string;
  etat: EtatTexte;
  avant: string | null;
  apres: string | null;
}

export interface DiffAnalyse {
  id: string;
  etat: "inchangee" | "changee";
  lignes_avant: number | null;
  lignes_apres: number | null;
}

export interface StructureComparaison {
  sections_avant: number;
  sections_apres: number;
  diapositives_avant: number;
  diapositives_apres: number;
}

export interface ComparaisonVersions {
  version_a: number;
  version_b: number;
  textes: DiffTexte[];
  analyses: DiffAnalyse[];
  structure: StructureComparaison;
}

export interface EntreeDifference {
  chemin: string;
  etat: Exclude<EtatTexte, "inchange">;
  libelle: string;
  avant: string | null;
  apres: string | null;
}

/** Ne garde que les textes changés, ajoutés ou retirés, dans l'ordre, avec un libellé lisible. */
export function listerDifferences(comparaison: ComparaisonVersions): EntreeDifference[] {
  const resultat: EntreeDifference[] = [];
  for (const texte of comparaison.textes) {
    if (texte.etat === "inchange") continue;
    resultat.push({
      chemin: texte.chemin,
      etat: texte.etat,
      libelle: libelleChamp(texte.chemin),
      avant: texte.avant,
      apres: texte.apres,
    });
  }
  return resultat;
}

/**
 * Chemin de la diapositive à ouvrir pour une différence : celle qui montre le texte dans la
 * version où il existe (la plus récente pour un texte modifié ou ajouté, l'ancienne pour un
 * texte retiré). L'autre diaporama affiche le même chemin ou son plus proche parent. `null` si
 * aucune version chargée ne montre le texte.
 */
export function cheminDeDifference(
  entree: Pick<EntreeDifference, "chemin" | "etat">,
  diapositivesA: readonly Diapositive[] | null,
  diapositivesB: readonly Diapositive[] | null,
): string | null {
  const ordre =
    entree.etat === "retire" ? [diapositivesA, diapositivesB] : [diapositivesB, diapositivesA];
  for (const diapositives of ordre) {
    const chemin = diapositives ? diapositiveDuTexte(entree.chemin, diapositives) : null;
    if (chemin !== null) return chemin;
  }
  return null;
}

/** Analyses dont les données figées diffèrent entre les deux versions. */
export function analysesChangees(comparaison: ComparaisonVersions): DiffAnalyse[] {
  return comparaison.analyses.filter((analyse) => analyse.etat === "changee");
}
