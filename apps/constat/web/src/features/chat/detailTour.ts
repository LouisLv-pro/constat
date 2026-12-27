// Spec 41 : logique pure du volet « Détail du tour » sous la dernière réponse.

import { partEnPourcent } from "@/lib/format";

export type NomSectionTete =
  "sources" | "glossaire" | "metriques" | "skills" | "documents" | "contexte_metier" | "memoire";

export type EtatSectionTete = "complete" | "reduite" | "coupee" | "vide";

export interface SectionDetail {
  caracteres?: number;
  etat: EtatSectionTete;
  niveau?: string | null;
  manquants?: number | null;
}

export interface GardePerimetreDetail {
  classee: boolean;
  probabilite: number | null;
  decision: string | null;
}

export interface GardeSkillDetail {
  nom: string | null;
  inconnu: boolean;
}

export interface GardesDetail {
  projet_valide: boolean;
  perimetre: GardePerimetreDetail;
  skill: GardeSkillDetail;
}

export interface TeteDetail {
  caracteres: number;
  tokens: number;
  ablations: string[];
  sections: Partial<Record<NomSectionTete, SectionDetail>> & Record<string, SectionDetail>;
}

/** Un passage donné au modèle (spec 35) : son numéro et sa section, jamais son texte. */
export interface PassageQueueDetail {
  numero: number;
  section: string | null;
}

export interface DocumentQueueDetail {
  id: string;
  origine: string;
  probabilite: number | null;
  /** Passages donnés au modèle ; absent d'un fil ancien ou d'un document pris en entier. */
  passages?: PassageQueueDetail[];
}

export interface AnalysesQueueDetail {
  listees: number;
  perimees: number;
}

export interface ReconnuQueueDetail {
  valeurs: number;
  termes: number;
  colonnes: number;
  noms_termes: string[];
  noms_colonnes: string[];
}

export interface QueueDetail {
  documents?: DocumentQueueDetail[];
  caracteres?: number;
  analyses?: AnalysesQueueDetail;
  reconnu?: ReconnuQueueDetail;
  certifiees?: string[];
}

export interface RaisonnementDetail {
  niveau: string | null;
  ignore: boolean;
}

export interface ModeleDetail {
  id: string;
  origine: string;
  raisonnement: RaisonnementDetail;
  agent: string | null;
}

export interface AppelModeleDetail {
  entree: number;
  cache_lu: number;
  cache_ecrit: number;
  sortie: number;
  duree_s?: number;
}

/** Spec 74 : un avertissement du relevé (sans détail) ; avant la spec, le code seul. */
export type AvertissementReleve = string | { code: string; classe: string; phrase: string };

export interface AppelOutilDetail {
  nom: string;
  etat: string;
  duree_s: number;
  avertissements: AvertissementReleve[];
}

const CLASSES_LISIBLES: Record<string, string> = {
  demontre: "réserve",
  hypothese: "hypothèse",
  contexte: "éclairage",
  consigne: "consigne",
};

/** La classe en clair (« réserve », « hypothèse », « éclairage »), sans le code interne. */
export function classeLisible(classe: string): string {
  return CLASSES_LISIBLES[classe] ?? classe;
}

export interface AppelsDetail {
  modele: AppelModeleDetail[];
  outils: AppelOutilDetail[];
}

export interface ContexteFixeDetail {
  prompt: number;
  schemas: number;
}

/** Relevé local du dernier tour écrit par l'agent (spec 41), sans aucun contenu. */
export interface DetailDuTour {
  gardes: GardesDetail;
  tete: TeteDetail | null;
  queue: QueueDetail | null;
  modele: ModeleDetail | null;
  appels: AppelsDetail;
  contexte_fixe: ContexteFixeDetail | null;
}

/** Ordre des sections de la tête tel que le code de l'agent les assemble. */
export const ORDRE_SECTIONS_TETE: readonly NomSectionTete[] = [
  "sources",
  "glossaire",
  "metriques",
  "skills",
  "documents",
  "contexte_metier",
  "memoire",
];

const LIBELLES_SECTIONS: Record<string, string> = {
  sources: "Sources",
  glossaire: "Glossaire",
  metriques: "Métriques",
  skills: "Skills",
  documents: "Documents",
  contexte_metier: "Contexte métier",
  memoire: "Mémoire",
};

const LIBELLES_NIVEAUX: Record<string, string> = {
  sans_exemples: "sans exemples",
  nom_et_type: "nom et type",
  complet: "complet",
};

/** Nom lisible d'une section de la tête. */
export function libelleSectionTete(nom: string): string {
  return LIBELLES_SECTIONS[nom] ?? nom.replace(/_/g, " ");
}

function libelleNiveau(niveau: string): string {
  return LIBELLES_NIVEAUX[niveau] ?? niveau.replace(/_/g, " ");
}

function texteManquants(compte: number, nomSection?: string): string {
  const n = compte.toLocaleString("fr-FR");
  const pluriel = compte > 1;
  switch (nomSection) {
    case "sources":
      return `${n} ${pluriel ? "colonnes non listées" : "colonne non listée"}`;
    case "memoire":
      return `${n} ${pluriel ? "caractères omis" : "caractère omis"}`;
    case "metriques":
      return `${n} ${pluriel ? "métriques omises" : "métrique omise"}`;
    case "skills":
      return `${n} ${pluriel ? "skills omis" : "skill omis"}`;
    case "documents":
      return `${n} ${pluriel ? "documents omis" : "document omis"}`;
    case "contexte_metier":
      return `${n} ${pluriel ? "événements omis" : "événement omis"}`;
    case "glossaire":
      return `${n} ${pluriel ? "manquants" : "manquant"}`;
    default:
      return `${n} ${pluriel ? "manquants" : "manquant"}`;
  }
}

/**
 * Texte de marquage d'une section de la tête : `null` quand elle est complète, sinon son état
 * lisible (`réduite`, `coupée`, `vide`), avec son niveau ou le compte de ce qui manque.
 * L'unité de `manquants` dépend de la section (colonnes, caractères, éléments).
 */
export function marqueSection(section: SectionDetail, nomSection?: string): string | null {
  switch (section.etat) {
    case "complete":
      return null;
    case "vide":
      return "vide";
    case "reduite": {
      const niveau = section.niveau?.trim();
      return niveau ? `réduite (${libelleNiveau(niveau)})` : "réduite";
    }
    case "coupee": {
      const manquants = section.manquants;
      if (typeof manquants === "number" && Number.isFinite(manquants) && manquants > 0) {
        return `coupée (${texteManquants(Math.floor(manquants), nomSection)})`;
      }
      return "coupée";
    }
  }
}

function positif(valeur: number): number {
  return Number.isFinite(valeur) && valeur > 0 ? valeur : 0;
}

/**
 * Part des tokens d'entrée (hors cache + lus en cache + écrits en cache, sur tous les appels du
 * tour) qui a été lue en cache, arrondie à l'entier. `null` sans appel ni entrée.
 */
export function texteCache(appels: readonly AppelModeleDetail[]): string | null {
  if (appels.length === 0) return null;
  let totalEntree = 0;
  let totalCacheLu = 0;
  for (const appel of appels) {
    const entree = positif(appel.entree);
    const cacheLu = positif(appel.cache_lu);
    const cacheEcrit = positif(appel.cache_ecrit);
    totalEntree += entree + cacheLu + cacheEcrit;
    totalCacheLu += cacheLu;
  }
  if (totalEntree <= 0) return null;
  const part = partEnPourcent(totalCacheLu / totalEntree);
  return `${part} % de l'entrée lue en cache`;
}

/**
 * Indice du message sous lequel afficher « Détail du tour » : le dernier message `"ai"`,
 * et seulement si le fil porte un détail ; sinon `null`.
 */
export function indiceLienDetail(types: readonly string[], detailPresent: boolean): number | null {
  if (!detailPresent) return null;
  for (let i = types.length - 1; i >= 0; i -= 1) {
    if (types[i] === "ai") return i;
  }
  return null;
}

/** Libellé d'une origine de modèle du relevé (`agent`, `fil`, `projet`, `defaut`). */
export function libelleOrigineModele(origine: string): string {
  switch (origine) {
    case "agent":
      return "agent";
    case "fil":
      return "conversation";
    case "projet":
      return "projet";
    case "defaut":
      return "défaut";
    default:
      return origine;
  }
}

/** Libellé d'une décision de la garde de périmètre. */
export function libelleDecisionPerimetre(decision: string | null): string {
  if (decision === "dans_le_sujet") return "dans le sujet";
  if (decision === "hors_sujet") return "hors sujet";
  return decision ?? "aucune";
}

/** Libellé d'une origine de document chargé dans la queue (`mention` ou `jev`). */
export function libelleOrigineDocument(origine: string): string {
  if (origine === "mention") return "mention";
  if (origine === "jev") return "Jev";
  return origine;
}
