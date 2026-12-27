// Spec 46, « Projets » : filtre dès qu'il y a plus de 8 projets, épinglés en tête, filtre
// « Archivés », confirmation de suppression par le nom exact. Logique pure.
import type { FicheProjet } from "@/lib/projets";
import { normaliserTexte } from "@/lib/rechercheConversations";

export const SEUIL_FILTRE_PROJETS = 8;

export function afficherFiltreProjets(projets: readonly FicheProjet[]): boolean {
  return projets.length > SEUIL_FILTRE_PROJETS;
}

/** Le filtre « Archivés » ne tient que s'il reste un projet archivé : sinon, la liste active. */
export function voirArchivesEffectif(projets: readonly FicheProjet[], voulu: boolean): boolean {
  return voulu && projets.some((p) => p.archive === true);
}

/**
 * Épinglés d'abord. Chaque groupe garde l'ordre reçu du serveur. Archivés masqués par défaut ;
 * `voirArchives` ne montre qu'eux.
 */
export function organiserProjets(
  projets: readonly FicheProjet[],
  { filtre = "", voirArchives = false }: { filtre?: string; voirArchives?: boolean } = {},
): { epingles: FicheProjet[]; autres: FicheProjet[] } {
  const requete = normaliserTexte(filtre.trim());
  const visibles = projets
    .filter((p) => (p.archive === true) === voirArchives)
    .filter((p) => requete === "" || normaliserTexte(p.nom).includes(requete));
  return {
    epingles: visibles.filter((p) => p.epingle === true),
    autres: visibles.filter((p) => p.epingle !== true),
  };
}

/** La suppression exige le nom exact retapé : ni casse ni espaces tolérés. */
export function confirmationSuppressionValide(nomProjet: string, saisie: string): boolean {
  return nomProjet !== "" && saisie === nomProjet;
}
