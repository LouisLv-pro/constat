// Logique pure de la fenêtre « Paramètres » : liste de rubriques, rubrique retenue, raccourci.
import { etatLocal, modifierEtatLocal } from "@/lib/etatInterface";

export interface RubriqueBase {
  id: string;
  libelle: string;
  groupe: string;
  /** Mots que la recherche du rail reconnaît en plus du libellé. */
  motsCles?: string[];
}

/**
 * Ids des rubriques de la fenêtre, dans l'ordre du rail. `RUBRIQUES` (`Parametres.tsx`) est typée
 * par `IdRubrique` : une rubrique hors de cette liste ne compile pas.
 */
export const IDS_RUBRIQUES = [
  "donnees",
  "glossaire",
  "metriques",
  "requetes-certifiees",
  "contexte-metier",
  "connaissances",
  "marque",
  "memoire",
  "automatisations",
  "contexte",
  "journal",
  "confidentialite",
  "general",
  "modeles",
  "fournisseurs",
  "cles",
  "usage",
  "skills",
  "agents",
  "apparence",
  "raccourcis",
  "a-propos",
] as const;

export type IdRubrique = (typeof IDS_RUBRIQUES)[number];

function estIdRubrique(id: string): id is IdRubrique {
  return (IDS_RUBRIQUES as readonly string[]).includes(id);
}

/**
 * Rubrique à ouvrir : celle d'un lien direct si elle existe, sinon la retenue. Ne retient rien :
 * un lien direct ne remplace pas le choix de l'utilisateur.
 */
export function rubriqueOuverte(demandee: string | null, retenue: string | null): string | null {
  return demandee !== null && estIdRubrique(demandee) ? demandee : retenue;
}

/** Document à ouvrir dans la rubrique Connaissances, et son passage cité (spec 51) ou `null`. */
export interface CibleDocument {
  document: string;
  passage: number | null;
}

/**
 * Ce que montre une rubrique ouverte par un lien : un document (Connaissances), une source
 * (Données), la carte d'un fournisseur dépliée ou la boîte d'ajout (Fournisseurs, specs 72 et 73).
 */
export type CibleParametres =
  CibleDocument | { source: string } | { fournisseur: string } | { ajout: true };

export function estCibleDocument(
  cible: CibleParametres | null | undefined,
): cible is CibleDocument {
  return typeof cible === "object" && cible !== null && "document" in cible;
}

/** Ouvre les Paramètres, sur une rubrique et, au besoin, sur le passage d'un document. */
export type OuvrirParametres = (rubrique?: string, cible?: CibleParametres) => void;

/**
 * Liens directs (specs 13 et 22) : point d'entrée de l'interface → rubrique où ouvrir la fenêtre.
 * Les valeurs sont des ids de `RUBRIQUES` (`Parametres.tsx`).
 */
export const LIENS_DIRECTS = {
  /** Complétude du contrat sous une source. */
  completude: "donnees",
  /** « Lu : » au-dessus d'une réponse. */
  documentLu: "connaissances",
  /** Erreur de clé absente dans la conversation. */
  cleAbsente: "fournisseurs",
  /** « Automatisation créée ». */
  automatisationCreee: "automatisations",
  /** Liste `@` vide. */
  mentionsVides: "connaissances",
  /** Liste `/` vide. */
  commandesVides: "skills",
  /** Réponse coupée par la limite de sortie (spec 81). */
  sortieCoupee: "general",
} as const satisfies Record<string, IdRubrique>;

/** Minuscules sans accent : la recherche ne les distingue pas. */
export function normaliser(texte: string): string {
  return texte.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
}

/** Rubriques dont le libellé ou un mot-clé contient la recherche, dans l'ordre déclaré. */
export function filtrerRubriques<R extends RubriqueBase>(rubriques: R[], recherche: string): R[] {
  const cherche = normaliser(recherche);
  if (!cherche) return rubriques;
  return rubriques.filter((r) =>
    [r.libelle, ...(r.motsCles ?? [])].some((texte) => normaliser(texte).includes(cherche)),
  );
}

/** Sans projet ouvert, seules les rubriques du harnais sont utilisables. */
export function rubriquesDisponibles<R extends RubriqueBase>(
  rubriques: R[],
  avecProjet: boolean,
): R[] {
  return avecProjet ? rubriques : rubriques.filter((r) => r.groupe === "Harnais");
}

export interface Groupe<R extends RubriqueBase> {
  groupe: string;
  rubriques: R[];
}

/** Regroupe les rubriques par groupe, dans l'ordre où elles sont déclarées. */
export function regrouper<R extends RubriqueBase>(rubriques: R[]): Groupe<R>[] {
  const groupes: Groupe<R>[] = [];
  for (const rubrique of rubriques) {
    const existant = groupes.find((g) => g.groupe === rubrique.groupe);
    if (existant) existant.rubriques.push(rubrique);
    else groupes.push({ groupe: rubrique.groupe, rubriques: [rubrique] });
  }
  return groupes;
}

/** Rubrique à ouvrir : la retenue si elle existe encore, sinon la première. */
export function rubriqueInitiale<R extends RubriqueBase>(
  rubriques: R[],
  retenue: string | null,
): R | undefined {
  return rubriques.find((r) => r.id === retenue) ?? rubriques[0];
}

export function lireRubriqueRetenue(): string | null {
  return etatLocal().derniereRubrique;
}

export function retenirRubrique(id: string) {
  modifierEtatLocal((etat) => ({ ...etat, derniereRubrique: id }));
}

interface Touche {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
}

/** `⌘,` sur macOS, `Ctrl+,` ailleurs. */
export function estRaccourciParametres(touche: Touche, mac: boolean): boolean {
  if (touche.key !== "," || touche.altKey || touche.shiftKey) return false;
  return mac ? touche.metaKey && !touche.ctrlKey : touche.ctrlKey && !touche.metaKey;
}

export function estMac(): boolean {
  return typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.userAgent);
}
