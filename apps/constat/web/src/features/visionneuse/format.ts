// Nombres d'un support, formatés en français avec l'unité de `encodage.unites`.

import { CELLULE_MASQUEE, type Encodage, type FormatChiffre } from "./types";

/** Seuil à partir duquel une étiquette de graphique passe en notation compacte (« 12,4 k »). */
export const SEUIL_COMPACT = 10_000;
/** Seuil à partir duquel une tuile KPI passe en notation compacte (« 12,4 M »). */
export const SEUIL_COMPACT_TUILE = 1_000_000;

const ESPACE_INSECABLE = String.fromCharCode(0xa0);
const ESPACE_FINE = String.fromCharCode(0x202f);

const formats = new Map<string, Intl.NumberFormat>();

function format(decimales: number, compact: boolean, signe: boolean): Intl.NumberFormat {
  const cle = `${decimales}|${compact}|${signe}`;
  let trouve = formats.get(cle);
  if (!trouve) {
    trouve = new Intl.NumberFormat("fr-FR", {
      maximumFractionDigits: decimales,
      notation: compact ? "compact" : "standard",
      signDisplay: signe ? "exceptZero" : "auto",
    });
    formats.set(cle, trouve);
  }
  return trouve;
}

/**
 * Décimales selon l'ordre de grandeur : 0 dès 100, 1 dès 10, 2 jusqu'à 1. Sous 1, deux chiffres
 * significatifs (0,0035 garde ses 4 décimales ; 0,118 s'écrit 0,12) pour ne jamais tomber à 0.
 */
export function decimalesPour(valeur: number): number {
  const absolue = Math.abs(valeur);
  if (absolue >= 100) return 0;
  if (absolue >= 10) return 1;
  if (absolue >= 1 || absolue === 0) return 2;
  return Math.min(20, Math.max(2, 1 - Math.floor(Math.log10(absolue))));
}

export interface OptionsNombre {
  /** Notation compacte au-delà de ce seuil (en valeur absolue) ; `Infinity` pour jamais. */
  compactDes?: number;
  /**
   * Spec 86 : décimales au plus, décidées par Python pour la colonne (`encodage.decimales`).
   * Absent (version publiée avant la spec) : `decimalesPour`, ou 1 en notation compacte.
   */
  decimales?: number;
  /** Signe toujours affiché (« +12 », « -3 ») : écarts et contributions. */
  signe?: boolean;
}

/**
 * Spec 87 : options d'écriture d'un encadré, d'un héros ou d'une tuile. Compacte (« 16,9 M € »)
 * si et seulement si Python a posé `format: "compact"` ; sinon l'écriture entière.
 */
export function optionsFormat(format: FormatChiffre | null | undefined): OptionsNombre {
  return format === "compact" ? { compactDes: 0 } : {};
}

/** Valeur absente d'une tuile ou d'une étiquette : un tiret demi-cadratin. */
export const VALEUR_ABSENTE = "–";

/**
 * Nombre seul, en français ; `null` (valeur absente) rend « – ». `•••` (valeur masquée) n'est
 * que celui des cellules de tableau que le serveur envoie déjà masquées.
 */
export function formaterNombre(valeur: number | null, options: OptionsNombre = {}): string {
  if (valeur === null || !Number.isFinite(valeur)) return VALEUR_ABSENTE;
  const compact = Math.abs(valeur) >= (options.compactDes ?? Infinity);
  const donnees = options.decimales;
  const decimales =
    donnees !== undefined && Number.isInteger(donnees) && donnees >= 0 && donnees <= 20
      ? donnees
      : compact
        ? 1
        : decimalesPour(valeur);
  return format(decimales, compact, options.signe === true).format(valeur);
}

/** Accole l'unité : « 12,5 % » (espace fine), « 1 234 € », « 3,2 jours ». */
export function avecUnite(nombre: string, unite: string | null | undefined): string {
  const propre = unite?.trim();
  if (!propre || nombre === CELLULE_MASQUEE || nombre === VALEUR_ABSENTE) return nombre;
  return `${nombre}${propre === "%" ? ESPACE_FINE : ESPACE_INSECABLE}${propre}`;
}

/** Valeur avec son unité ; `null` rend « – », sans unité. */
export function formaterValeur(
  valeur: number | null,
  unite: string | null | undefined,
  options: OptionsNombre = {},
): string {
  return avecUnite(formaterNombre(valeur, options), unite);
}

/** Écart d'un indicateur, signé, avec son unité (« +1 234 € ») ; absent : « – ». */
export function texteEcart(ecart: number | null, unite: string | null | undefined): string {
  return formaterValeur(ecart, unite, { compactDes: SEUIL_COMPACT_TUILE, signe: true });
}

/** Évolution en pourcentage, signée (« +5,2 % ») ; absente (précédente nulle ou à 0) : « – ». */
export function texteEvolution(evolution: number | null): string {
  return formaterValeur(evolution, "%", { signe: true });
}

/**
 * Flèche d'un écart, lue avec le texte : le sens ne repose jamais sur la couleur seule. Hausse
 * « ▲ », baisse « ▼ », stable « = », absent : rien.
 */
export function flecheEcart(ecart: number | null): string {
  if (ecart === null || !Number.isFinite(ecart)) return "";
  return ecart > 0 ? "▲" : ecart < 0 ? "▼" : "=";
}

/**
 * Unité de la série d'index `index` : sans `serie`, la série i est la colonne `valeurs[i]` ;
 * avec `serie` (lignes pivotées), toutes les séries ont l'unité de l'unique colonne de valeurs.
 * À défaut, l'unité rangée sous le nom de la série, sinon aucune.
 */
export function uniteDe(encodage: Encodage, index: number, nomSerie?: string): string | null {
  const colonne = encodage.serie === null ? encodage.valeurs[index] : encodage.valeurs[0];
  const parColonne = colonne !== undefined ? encodage.unites[colonne] : undefined;
  if (parColonne) return parColonne;
  return (nomSerie !== undefined ? encodage.unites[nomSerie] : null) ?? null;
}

/**
 * Spec 86 : décimales de la série d'index `index`, lues comme `uniteDe` (colonne de valeurs, ou
 * l'unique colonne quand `serie` pivote les lignes) ; `undefined` pour un ancien encodage.
 */
export function decimalesDe(encodage: Encodage, index: number): number | undefined {
  const colonne = encodage.serie === null ? encodage.valeurs[index] : encodage.valeurs[0];
  return colonne !== undefined ? encodage.decimales?.[colonne] : undefined;
}

/**
 * Spec 86 : décimales communes au réalisé et à son objectif (même unité, même axe) : la plus
 * grande des deux colonnes ; `undefined` pour un ancien encodage.
 */
export function decimalesRealiseObjectif(encodage: Encodage): number | undefined {
  const colonnes = [encodage.valeurs[0], encodage.objectif ?? undefined];
  const connues = colonnes
    .map((c) => (c !== undefined ? encodage.decimales?.[c] : undefined))
    .filter((d): d is number => d !== undefined);
  return connues.length > 0 ? Math.max(...connues) : undefined;
}

/** Unité commune à toutes les séries d'un graphique (pour l'axe), ou `null` si elles diffèrent. */
export function uniteCommune(encodage: Encodage, noms: string[]): string | null {
  const unites = new Set(noms.map((nom, i) => uniteDe(encodage, i, nom)));
  if (unites.size !== 1) return null;
  return [...unites][0] ?? null;
}

const RE_MOIS = /^(\d{4})-(\d{2})$/;
const RE_JOUR = /^(\d{4})-(\d{2})-(\d{2})$/;
const RE_PERIODE = /^(\d{4})-([TS])([1-4])$/;
const FORMAT_MOIS = new Intl.DateTimeFormat("fr-FR", {
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
const FORMAT_JOUR = new Intl.DateTimeFormat("fr-FR", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

/**
 * Libellé lisible d'une catégorie de période (`2026-03` → « mars 2026 », `2026-T1` → « T1 2026 »,
 * `2026-03-14` → « 14 mars 2026 ») ; toute autre catégorie est rendue telle quelle.
 */
export function libelleCategorie(categorie: string): string {
  const mois = RE_MOIS.exec(categorie);
  if (mois) {
    const m = Number(mois[2]);
    if (m >= 1 && m <= 12) return FORMAT_MOIS.format(Date.UTC(Number(mois[1]), m - 1, 1));
  }
  const jour = RE_JOUR.exec(categorie);
  if (jour) {
    const date = Date.UTC(Number(jour[1]), Number(jour[2]) - 1, Number(jour[3]));
    if (!Number.isNaN(date)) return FORMAT_JOUR.format(date);
  }
  const periode = RE_PERIODE.exec(categorie);
  if (periode) return `${periode[2]}${periode[3]} ${periode[1]}`;
  return categorie;
}

// `\s` couvre l'espace insécable et l'espace fine des nombres déjà formatés en français.
const RE_NOMBRE_BRUT = /^[-+−]?\d[\d\s]*([.,]\d+)?\s?%?$/;

/** Une cellule de tableau a-t-elle la forme d'un nombre ? (alignement à droite seulement) */
export function aFormeDeNombre(cellule: string): boolean {
  return RE_NOMBRE_BRUT.test(cellule.trim());
}

/**
 * Colonnes à aligner à droite : celles dont toutes les cellules non masquées ont la forme d'un
 * nombre. Une colonne entièrement masquée (ou vide) s'aligne à gauche.
 */
export function colonnesNumeriques(
  nombreColonnes: number,
  lignes: readonly (readonly string[])[],
): boolean[] {
  return Array.from({ length: nombreColonnes }, (_, c) => {
    const visibles = lignes
      .map((ligne) => ligne[c] ?? "")
      .filter((cellule) => cellule !== CELLULE_MASQUEE);
    return visibles.length > 0 && visibles.every(aFormeDeNombre);
  });
}
