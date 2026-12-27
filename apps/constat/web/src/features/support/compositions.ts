// Spec 55 : menu de composition d'un graphique. Le serveur décide des candidates et de leur ordre ;
// le web ne fait que les nommer et dire d'où vient le choix.

import { cheminCorrespondant } from "@/features/visionneuse/navigation";
import type { ChoisiePar, Composition, Diapositive, Graphique } from "@/features/visionneuse/types";

const LIBELLES_COMPOSITION: Record<Composition, string> = {
  chiffre_cle: "Chiffre clé",
  rangee_kpi: "Rangée de chiffres clés",
  barres: "Barres",
  barres_groupees: "Barres groupées",
  barres_empilees: "Barres empilées",
  courbe: "Courbe",
  contributions: "Contributions à l'écart",
  kpi_tendance: "Indicateur et tendance",
  barres_courbe: "Barres et courbe",
  cascade: "Cascade",
  realise_objectif: "Réalisé et objectif",
  tableau: "Tableau",
  anneau: "Anneau",
  barres_classees: "Barres classées",
  aire: "Aire",
  pente: "Pente",
  carte_chaleur: "Carte de chaleur",
  petits_multiples: "Petits multiples",
  nuage: "Nuage de points",
  escalier: "Escalier",
  intervalles: "Intervalles",
};

const LIBELLES_ORIGINE: Record<ChoisiePar, string> = {
  regle: "choisi par la règle",
  modele: "choisi par le modèle",
  jev: "choisi par Jev",
  utilisateur: "choisi par toi",
};

/** Libellé français d'une composition ; une composition inconnue est rendue telle quelle. */
export function libelleComposition(composition: string): string {
  return (LIBELLES_COMPOSITION as Record<string, string>)[composition] ?? composition;
}

/** D'où vient la composition affichée ; une origine inconnue ne dit rien. */
export function libelleOrigine(choisiePar: string): string | null {
  return (LIBELLES_ORIGINE as Record<string, string>)[choisiePar] ?? null;
}

/** Les candidates proposées par le menu : toutes sauf celle qui est affichée, dans l'ordre reçu. */
export function autresCandidates(graphique: Pick<Graphique, "composition" | "candidates">) {
  return graphique.candidates.filter((c) => c !== graphique.composition);
}

/** Le menu n'a de sens que s'il propose une autre composition (un graphique rendu en tableau à la
 * lecture, parce qu'un axe est devenu sensible, n'a que `tableau`). */
export function afficheMenuComposition(
  graphique: Pick<Graphique, "composition" | "candidates">,
): boolean {
  return autresCandidates(graphique).length > 0;
}

/** Graphiques de la diapositive affichée pour ce chemin (aucun hors d'une preuve). */
export function graphiquesAffiches(
  diapositives: readonly Diapositive[],
  chemin: string | null,
): Graphique[] {
  const courant = cheminCorrespondant(diapositives, chemin);
  const diapositive = diapositives.find((d) => d.chemin === courant);
  return diapositive?.gabarit === "preuve" ? diapositive.graphiques : [];
}
