import type { CleDecisionJev } from "@/lib/projets";

/** Une décision Jev telle que la rubrique Journal la présente (specs 42 et 56). */
export interface DescriptifDecision {
  cle: CleDecisionJev;
  libelle: string;
  portee: "Tour" | "Dépôt" | "Support";
  reglage: string;
}

/** Les décisions Jev comptées par la rubrique Journal, dans l'ordre d'affichage. */
export const DECISIONS_JEV: readonly DescriptifDecision[] = [
  { cle: "nature", libelle: "Nature de la demande", portee: "Tour", reglage: "CONSTAT_JEV_NATURE" },
  {
    cle: "a_enregistrer",
    libelle: "Information à enregistrer",
    portee: "Tour",
    reglage: "CONSTAT_JEV_A_ENREGISTRER",
  },
  {
    cle: "doublon",
    libelle: "Note ou événement déjà enregistré",
    portee: "Tour",
    reglage: "CONSTAT_JEV_DOUBLON",
  },
  { cle: "skill", libelle: "Proposition de skill", portee: "Tour", reglage: "CONSTAT_JEV_SKILL" },
  {
    cle: "trame",
    libelle: "Trame d'un tableau de bord",
    portee: "Tour",
    reglage: "CONSTAT_JEV_TRAME",
  },
  {
    cle: "sensible",
    libelle: "Colonne sensible",
    portee: "Dépôt",
    reglage: "CONSTAT_JEV_SENSIBLE",
  },
  { cle: "role", libelle: "Rôle de colonne", portee: "Dépôt", reglage: "CONSTAT_JEV_ROLE" },
  { cle: "additivite", libelle: "Additivité", portee: "Dépôt", reglage: "CONSTAT_JEV_ADDITIVITE" },
  {
    cle: "composition",
    libelle: "Composition d'un graphique",
    portee: "Support",
    reglage: "CONSTAT_JEV_COMPOSITION",
  },
  {
    cle: "gabarit",
    libelle: "Gabarit d'une diapositive",
    portee: "Support",
    reglage: "CONSTAT_JEV_GABARIT",
  },
];
