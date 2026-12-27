// Spec 48 : structure du rail après le lot 3, navigation clavier et vue étroite (< 640 px).
import { normaliser } from "./rubriques";

export type GroupeRail = "Projet" | "Harnais";
export type IntertitreRail = "Données du projet" | "Suivi" | "Harnais";

export interface DefinitionRubrique {
  id: string;
  libelle: string;
  groupe: GroupeRail;
  intertitre: IntertitreRail;
}

export interface RubriqueLivree {
  id: string;
  libelle?: string;
  motsCles?: string[];
}

export interface SectionRail<R extends RubriqueLivree = RubriqueLivree> {
  groupe: GroupeRail;
  intertitre: IntertitreRail;
  rubriques: R[];
}

export interface OptionsRail {
  avecProjet?: boolean;
  recherche?: string;
}

export interface ActionClavierRail {
  focus: string | null;
  ouvrir: string | null;
}

export interface VueFenetre {
  mode: "double" | "liste" | "rubrique";
  afficherRail: boolean;
  afficherContenu: boolean;
  afficherRetour: boolean;
}

export const SEUIL_FENETRE_ETROITE = 640;

/** Les 21 rubriques du tableau de la spec 48, dans leur ordre exact et sous leurs intertitres. */
export const STRUCTURE_RAIL: readonly DefinitionRubrique[] = [
  { id: "donnees", libelle: "Données", groupe: "Projet", intertitre: "Données du projet" },
  { id: "glossaire", libelle: "Glossaire", groupe: "Projet", intertitre: "Données du projet" },
  { id: "metriques", libelle: "Métriques", groupe: "Projet", intertitre: "Données du projet" },
  {
    id: "requetes-certifiees",
    libelle: "Requêtes certifiées",
    groupe: "Projet",
    intertitre: "Données du projet",
  },
  {
    id: "contexte-metier",
    libelle: "Contexte métier",
    groupe: "Projet",
    intertitre: "Données du projet",
  },
  {
    id: "connaissances",
    libelle: "Connaissances",
    groupe: "Projet",
    intertitre: "Données du projet",
  },
  { id: "marque", libelle: "Marque", groupe: "Projet", intertitre: "Données du projet" },
  { id: "memoire", libelle: "Mémoire", groupe: "Projet", intertitre: "Données du projet" },
  {
    id: "automatisations",
    libelle: "Automatisations",
    groupe: "Projet",
    intertitre: "Données du projet",
  },
  { id: "contexte", libelle: "Contexte", groupe: "Projet", intertitre: "Suivi" },
  { id: "journal", libelle: "Journal", groupe: "Projet", intertitre: "Suivi" },
  { id: "confidentialite", libelle: "Confidentialité", groupe: "Projet", intertitre: "Suivi" },
  { id: "general", libelle: "Général", groupe: "Harnais", intertitre: "Harnais" },
  { id: "modeles", libelle: "Modèles", groupe: "Harnais", intertitre: "Harnais" },
  { id: "fournisseurs", libelle: "Fournisseurs", groupe: "Harnais", intertitre: "Harnais" },
  { id: "cles", libelle: "Services", groupe: "Harnais", intertitre: "Harnais" },
  { id: "usage-et-cout", libelle: "Usage et coût", groupe: "Harnais", intertitre: "Harnais" },
  { id: "skills", libelle: "Skills", groupe: "Harnais", intertitre: "Harnais" },
  { id: "agents", libelle: "Agents", groupe: "Harnais", intertitre: "Harnais" },
  { id: "apparence", libelle: "Apparence", groupe: "Harnais", intertitre: "Harnais" },
  { id: "raccourcis", libelle: "Raccourcis", groupe: "Harnais", intertitre: "Harnais" },
  { id: "a-propos", libelle: "À propos", groupe: "Harnais", intertitre: "Harnais" },
];

/**
 * Range les rubriques livrées dans l'ordre exact de `STRUCTURE_RAIL`, sous leurs intertitres.
 * Écarte toute rubrique absente de `livrees`, les intertitres vides, le groupe « Projet » sans
 * projet ouvert, et applique la recherche (sans casse ni accent, sur libellé et mots-clés).
 */
export function sectionsDuRail<R extends RubriqueLivree>(
  livrees: readonly R[],
  options: OptionsRail = {},
): SectionRail<R>[] {
  const avecProjet = options.avecProjet ?? true;
  const cherche = normaliser(options.recherche ?? "");
  const parId = new Map<string, R>();
  for (const r of livrees) parId.set(r.id, r);

  const sections: SectionRail<R>[] = [];
  for (const def of STRUCTURE_RAIL) {
    if (!avecProjet && def.groupe === "Projet") continue;
    const rubrique = parId.get(def.id);
    if (!rubrique) continue;
    if (cherche) {
      const textes = [rubrique.libelle ?? def.libelle, ...(rubrique.motsCles ?? [])];
      if (!textes.some((t) => normaliser(t).includes(cherche))) continue;
    }
    const existante = sections.find((s) => s.intertitre === def.intertitre);
    if (existante) existante.rubriques.push(rubrique);
    else sections.push({ groupe: def.groupe, intertitre: def.intertitre, rubriques: [rubrique] });
  }
  return sections;
}

/** Navigation au clavier dans le rail : flèches haut/bas (en boucle) et Entrée pour ouvrir. */
export function actionClavierRail(
  idsVisibles: readonly string[],
  actif: string | null,
  touche: string,
): ActionClavierRail {
  if (idsVisibles.length === 0) return { focus: null, ouvrir: null };
  const indice = actif === null ? -1 : idsVisibles.indexOf(actif);

  if (touche === "ArrowDown") {
    const suivant = indice === -1 ? 0 : (indice + 1) % idsVisibles.length;
    return { focus: idsVisibles[suivant] ?? null, ouvrir: null };
  }
  if (touche === "ArrowUp") {
    const precedent = indice <= 0 ? idsVisibles.length - 1 : indice - 1;
    return { focus: idsVisibles[precedent] ?? null, ouvrir: null };
  }
  if (touche === "Enter") {
    const cible = indice >= 0 ? (idsVisibles[indice] ?? null) : (idsVisibles[0] ?? null);
    return { focus: cible, ouvrir: cible };
  }
  return { focus: actif, ouvrir: null };
}

/** Roving tabindex : `0` sur la seule rubrique active (ou la première visible), `-1` ailleurs. */
export function tabIndexRail(
  id: string,
  actif: string | null,
  idsVisibles: readonly string[],
): 0 | -1 {
  const cible = actif !== null && idsVisibles.includes(actif) ? actif : (idsVisibles[0] ?? null);
  return id === cible ? 0 : -1;
}

/** Entrée dans la recherche du rail ouvre le premier résultat visible, ou ne fait rien. */
export function entreeRechercheRail(idsFiltres: readonly string[], touche: string): string | null {
  if (touche !== "Enter" || idsFiltres.length === 0) return null;
  return idsFiltres[0] ?? null;
}

/** Vrai strictement sous 640 pixels. */
export function estFenetreEtroite(largeur: number): boolean {
  return largeur < SEUIL_FENETRE_ETROITE;
}

/** Répartition rail / contenu / bouton retour selon la largeur et la rubrique ouverte. */
export function vueFenetreParametres(largeur: number, rubriqueOuverte: string | null): VueFenetre {
  if (!estFenetreEtroite(largeur)) {
    return { mode: "double", afficherRail: true, afficherContenu: true, afficherRetour: false };
  }
  if (rubriqueOuverte === null) {
    return { mode: "liste", afficherRail: true, afficherContenu: false, afficherRetour: false };
  }
  return { mode: "rubrique", afficherRail: false, afficherContenu: true, afficherRetour: true };
}
