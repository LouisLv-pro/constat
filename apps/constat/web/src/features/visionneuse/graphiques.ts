// Préparation pure des graphiques : lignes au format Recharts, couleurs par rôle. Les séries
// sont nommées `s0`, `s1`… : un nom de série vient des données, il ne sert que de libellé (il ne
// doit ni entrer dans une feuille de style ni être lu comme un chemin par Recharts).

import type { DonneesCascade, DonneesSeries, Etiquettes, Graphique, Polarite } from "./types";

export type LigneGraphique = { categorie: string } & Record<`s${number}`, number | null>;

/** Clé Recharts de la série d'index `i`. */
export function cleSerie(i: number): `s${number}` {
  return `s${i}`;
}

/** Une ligne par catégorie, une clé `s<i>` par série ; une valeur manquante vaut `null`. */
export function lignesGraphique(donnees: DonneesSeries): LigneGraphique[] {
  return donnees.categories.map((categorie, j) => {
    const ligne = { categorie } as LigneGraphique;
    donnees.series.forEach((serie, i) => {
      const valeur = serie.valeurs[j];
      ligne[cleSerie(i)] = typeof valeur === "number" && Number.isFinite(valeur) ? valeur : null;
    });
    return ligne;
  });
}

/** Couleur de la série d'index `i` (palette de la marque ou par défaut, cinq au plus). */
export function couleurSerie(i: number): string {
  return `var(--chart-${(i % 5) + 1})`;
}

/**
 * Spec 78 : les étiquettes décidées par Python (`directes` jusqu'à trois séries, `legende`
 * au-delà) ; un ancien support sans `etiquettes` garde son seuil d'affichage.
 */
export function etiquettesDirectes(
  etiquettes: Etiquettes | undefined,
  nombreSeries: number,
): boolean {
  if (etiquettes === "directes") return true;
  if (etiquettes === "legende") return false;
  return nombreSeries <= 4;
}

export const COULEUR_ATTENUEE = "var(--color-series-muted)";

/**
 * Une catégorie garde sa couleur si rien n'est mis en avant ou si c'est elle ; sinon elle passe
 * au ton neutre.
 */
export function couleurCategorie(
  categorie: string,
  miseEnAvant: string | null,
  couleur: string,
): string {
  return miseEnAvant === null || categorie === miseEnAvant ? couleur : COULEUR_ATTENUEE;
}

/** La mise en avant désigne-t-elle une catégorie présente ? (sinon elle est ignorée) */
export function miseEnAvantPresente(
  categories: readonly string[],
  miseEnAvant: string | null,
): string | null {
  return miseEnAvant !== null && categories.includes(miseEnAvant) ? miseEnAvant : null;
}

export type Sens = "favorable" | "defavorable" | "neutre";

/** Sens d'une contribution : son signe lu à travers la polarité de la mesure. */
export function sensContribution(valeur: number | null, polarite: Polarite | null): Sens {
  if (valeur === null || valeur === 0) return "neutre";
  if (polarite === "HIGHER_IS_BETTER") return valeur > 0 ? "favorable" : "defavorable";
  if (polarite === "LOWER_IS_BETTER") return valeur < 0 ? "favorable" : "defavorable";
  return "neutre";
}

const COULEURS_SENS: Record<Sens, string> = {
  favorable: "var(--color-trend-favorable)",
  defavorable: "var(--color-trend-unfavorable)",
  neutre: "var(--color-trend-neutral)",
};

/** Couleur de sens d'une contribution (jetons fixes de DESIGN.md, jamais la marque). */
export function couleurSens(valeur: number | null, polarite: Polarite | null): string {
  return COULEURS_SENS[sensContribution(valeur, polarite)];
}

/** Bornes d'un axe de valeurs qui inclut zéro, avec une marge pour les étiquettes directes. */
export function domaineAvecZero(
  valeurs: readonly (number | null)[],
  marge = 0.18,
): [number, number] {
  let min = 0;
  let max = 0;
  for (const v of valeurs) {
    if (v === null || !Number.isFinite(v)) continue;
    if (v < min) min = v;
    if (v > max) max = v;
  }
  const etendue = max - min || 1;
  return [min < 0 ? min - etendue * marge : 0, max > 0 ? max + etendue * marge : 0];
}

/**
 * Sens d'un réalisé face à son objectif (spec 57) : atteint (favorable) ou non (défavorable)
 * selon la polarité ; neutre sans polarité orientée ou sans l'une des deux valeurs.
 */
export function sensAtteinte(
  realise: number | null,
  objectif: number | null,
  polarite: Polarite | null,
): Sens {
  if (realise === null || objectif === null) return "neutre";
  if (!Number.isFinite(realise) || !Number.isFinite(objectif)) return "neutre";
  if (polarite === "HIGHER_IS_BETTER") return realise >= objectif ? "favorable" : "defavorable";
  if (polarite === "LOWER_IS_BETTER") return realise <= objectif ? "favorable" : "defavorable";
  return "neutre";
}

/** Couleur d'un sens (jetons fixes de DESIGN.md, jamais la marque). */
export function couleurDeSens(sens: Sens): string {
  return COULEURS_SENS[sens];
}

/**
 * Barre d'une cascade, en unités de la mesure : `bas` et `haut` bornent la barre ; `fin` est le
 * niveau où elle s'arrête (départ du trait qui la relie à la suivante). `cle` est unique (une
 * étape peut porter le nom d'une période).
 */
export interface BarreCascade {
  cle: string;
  libelle: string;
  total: boolean;
  valeur: number | null;
  bas: number;
  haut: number;
  fin: number;
}

function finie(v: number | null | undefined): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/**
 * Positions des barres d'une cascade (mise en page, aucune règle) : les deux totaux partent de
 * zéro ; chaque étape flotte du niveau atteint par la précédente à ce niveau plus sa valeur. Le
 * total d'arrivée est dessiné tel que le serveur le donne, jamais d'après le cumul des étapes.
 * Une valeur absente donne une barre plate au niveau courant.
 */
export function positionsCascade(donnees: DonneesCascade): BarreCascade[] {
  const total = (cle: string, libelle: string, valeur: number | null): BarreCascade => {
    const v = finie(valeur) ? valeur : 0;
    return {
      cle,
      libelle,
      total: true,
      valeur: finie(valeur) ? valeur : null,
      bas: Math.min(0, v),
      haut: Math.max(0, v),
      fin: v,
    };
  };
  const depart = total("depart", donnees.depart.libelle, donnees.depart.valeur);
  let courant = depart.fin;
  const etapes = donnees.etapes.map((etape, i): BarreCascade => {
    const v = finie(etape.valeur) ? etape.valeur : 0;
    const debut = courant;
    courant += v;
    return {
      cle: `e${i}`,
      libelle: etape.categorie,
      total: false,
      valeur: finie(etape.valeur) ? etape.valeur : null,
      bas: Math.min(debut, courant),
      haut: Math.max(debut, courant),
      fin: courant,
    };
  });
  return [depart, ...etapes, total("arrivee", donnees.arrivee.libelle, donnees.arrivee.valeur)];
}

/** Étendue de l'axe des valeurs d'une cascade ; `coupe` : il ne part pas de zéro. */
export interface EtendueCascade {
  min: number;
  max: number;
  coupe: boolean;
}

/** En deçà de cette part du plus grand total, l'étendue des cumuls est jugée étroite. */
const PART_ETENDUE_LARGE = 0.25;
/** Part de la hauteur que les étapes occupent (visée, et plancher accepté). */
const PART_ETAPES_VISEE = 2 / 3;
const PART_ETAPES_MIN = 0.5;
/** Part de la hauteur que la plus basse barre de total garde au moins. */
const PART_TOTAL_MIN = 0.25;

/** Pas ronds (1, 2, 2,5 ou 5 × 10^n) compris entre `de` et `a`, du plus petit au plus grand. */
function pasRonds(de: number, a: number): number[] {
  const pas: number[] = [];
  for (let n = Math.floor(Math.log10(de)) - 1; 10 ** n <= a; n++) {
    for (const facteur of [1, 2, 2.5, 5]) {
      const v = Number((facteur * 10 ** n).toPrecision(12));
      if (v >= de && v <= a) pas.push(v);
    }
  }
  return pas;
}

/**
 * Graduations d'un axe coupé, de `min` à `max` (bornes de `etendueCascade`, multiples d'un pas
 * rond) : le pas rond qui donne le plus près de quatre intervalles. `min` en est la première.
 */
export function graduationsCoupees(min: number, max: number): number[] {
  const etendue = max - min;
  let meilleur = 0;
  let ecart = Infinity;
  for (const pas of pasRonds(etendue / 8, etendue / 2)) {
    const intervalles = etendue / pas;
    const reste = Math.abs(min / pas - Math.round(min / pas));
    if (reste > 1e-9 || Math.abs(intervalles - Math.round(intervalles)) > 1e-9) continue;
    if (Math.abs(intervalles - 4) < ecart) {
      meilleur = pas;
      ecart = Math.abs(intervalles - 4);
    }
  }
  if (meilleur === 0) return [min, max];
  const n = Math.round(etendue / meilleur);
  return Array.from({ length: n + 1 }, (_, k) => Number((min + k * meilleur).toPrecision(12)));
}

/**
 * Étendue de l'axe d'une cascade (mise en page, aucune règle métier). Elle part de zéro quand
 * l'étendue des cumuls (du point le plus bas au plus haut, étapes et totaux compris) fait au
 * moins le quart du plus grand total, et dans tout cas où un cumul ou un total est négatif ou
 * nul. Sinon l'axe est coupé : il commence à une valeur ronde sous le point le plus bas, choisie
 * pour que les étapes occupent environ les deux tiers de la hauteur (au moins la moitié) et que
 * la plus basse barre de total garde au moins le quart. Les bornes sont des multiples d'un pas
 * rond (2 à 6 intervalles) : voir `graduationsCoupees`, dont la première graduation est `min`.
 */
export function etendueCascade(barres: readonly BarreCascade[]): EtendueCascade {
  const niveaux = barres.flatMap((b) => (b.total ? [b.fin] : [b.bas, b.haut])).filter(finie);
  const totaux = barres.filter((b) => b.total).map((b) => b.fin);
  const bas = niveaux.length > 0 ? Math.min(...niveaux) : 0;
  const haut = niveaux.length > 0 ? Math.max(...niveaux) : 0;
  const depuisZero: EtendueCascade = {
    min: Math.min(0, bas),
    max: Math.max(0, haut),
    coupe: false,
  };
  const plusGrandTotal = totaux.length > 0 ? Math.max(...totaux.map(Math.abs)) : 0;
  const ecart = haut - bas;
  if (bas <= 0 || totaux.some((t) => t <= 0)) return depuisZero;
  if (ecart <= 0 || ecart >= PART_ETENDUE_LARGE * plusGrandTotal) return depuisZero;
  const plusPetitTotal = Math.min(...totaux);
  let meilleur: (EtendueCascade & { distance: number }) | null = null;
  for (const pas of pasRonds(ecart / 16, ecart * 2)) {
    // Toutes les bornes basses et hautes rondes à portée : sous le point le plus bas (strictement),
    // au niveau du plus haut ou au-dessus.
    const kBas = Math.floor((bas - 1e-9 * pas) / pas);
    const kHaut = Math.ceil((haut - 1e-9 * pas) / pas);
    for (let kMin = kBas; kMin >= kBas - 8 && kMin > 0; kMin--) {
      for (let kMax = kHaut; kMax <= kHaut + 8; kMax++) {
        const intervalles = kMax - kMin;
        if (intervalles < 2 || intervalles > 6) continue;
        const min = Number((kMin * pas).toPrecision(12));
        const max = Number((kMax * pas).toPrecision(12));
        const etapes = ecart / (max - min);
        if (etapes < PART_ETAPES_MIN) continue;
        if ((plusPetitTotal - min) / (max - min) < PART_TOTAL_MIN) continue;
        const distance = Math.abs(etapes - PART_ETAPES_VISEE);
        if (meilleur === null || distance < meilleur.distance - 1e-9) {
          meilleur = { min, max, coupe: true, distance };
        }
      }
    }
  }
  return meilleur === null ? depuisZero : { min: meilleur.min, max: meilleur.max, coupe: true };
}

/**
 * Noms des séries d'un graphique, pour ses en-têtes ; aucun pour les compositions sans séries
 * (tuiles, tableau, indicateur et tendance, cascade, réalisé et objectif).
 */
export function nomsDesSeries(graphique: Graphique): string[] {
  switch (graphique.composition) {
    case "tableau":
    case "chiffre_cle":
    case "rangee_kpi":
    case "kpi_tendance":
    case "cascade":
    case "realise_objectif":
    case "pente":
    case "carte_chaleur":
    case "petits_multiples":
    case "nuage":
    case "intervalles":
      return [];
    default:
      return graphique.donnees.series.map((s) => s.nom);
  }
}

/** Part de la teinte dans la plus faible case colorée de la carte de chaleur, en %. */
const TEINTE_MIN = 12;

/**
 * Couleur d'une case de la carte de chaleur (spec 77). Python donne `min` et `max` ; le web colore
 * par la place de la valeur entre les bornes. Échelle séquentielle (`series-1` sur le fond de la
 * diapositive, `canvas`) quand la mesure ne change pas de signe, divergente autour de zéro sinon
 * (`series-1` au-dessus, `series-2` en dessous, zéro neutre, même intensité des deux côtés).
 */
export function couleurChaleur(valeur: number, min: number, max: number): string {
  const fond = "var(--color-canvas)";
  const part = intensiteChaleur(valeur, min, max);
  if (min < 0 && max > 0) {
    if (part === 0) return fond;
    const serie = valeur < 0 ? "var(--chart-2)" : "var(--chart-1)";
    return `color-mix(in srgb, ${serie} ${teintePour(part)}%, ${fond})`;
  }
  return `color-mix(in srgb, var(--chart-1) ${teintePour(part)}%, ${fond})`;
}

function teintePour(part: number): number {
  return Math.round(TEINTE_MIN + part * (100 - TEINTE_MIN));
}

/**
 * Intensité (0 à 1) d'une case : sa place entre `min` et `max`, ou, pour une échelle divergente,
 * sa distance à zéro sur la plus grande des deux bornes (les deux côtés ont la même échelle).
 */
export function intensiteChaleur(valeur: number, min: number, max: number): number {
  if (min < 0 && max > 0) return Math.min(1, Math.abs(valeur) / Math.max(-min, max));
  const etendue = max - min;
  return etendue > 0 ? Math.min(1, Math.max(0, (valeur - min) / etendue)) : 1;
}

/** Toutes les valeurs d'un graphique, à plat. */
export function toutesLesValeurs(donnees: DonneesSeries): (number | null)[] {
  return donnees.series.flatMap((s) => s.valeurs);
}

/**
 * Spec 113 : ce que l'axe des valeurs d'une courbe doit contenir : les séries, leurs bandes, les
 * repères, et l'axe horizontal quand la diagonale demande deux axes identiques.
 */
export function valeursAMontrer(donnees: DonneesSeries): (number | null)[] {
  return [
    ...toutesLesValeurs(donnees),
    ...(donnees.bandes ?? []).flatMap((b) => [...b.bas, ...b.haut]),
    ...(donnees.reperes ?? []).map((r) => r.valeur),
    ...(donnees.diagonale ? (donnees.axe?.valeurs ?? []) : []),
  ];
}

/**
 * Index des points à marquer sur une courbe : tous s'il y en a peu, sinon seulement les points
 * isolés entre deux trous (une valeur seule entre deux `null` disparaîtrait sans point).
 */
export function pointsAMarquer(valeurs: readonly (number | null)[], seuil = 24): Set<number> {
  const marques = new Set<number>();
  valeurs.forEach((v, i) => {
    if (v === null) return;
    const isole = (valeurs[i - 1] ?? null) === null && (valeurs[i + 1] ?? null) === null;
    if (valeurs.length <= seuil || isole) marques.add(i);
  });
  return marques;
}

/** Pas « rond » (1, 2, 2,5 ou 5 × 10^n) proche de `brut`. */
function pasRond(brut: number): number {
  const puissance = 10 ** Math.floor(Math.log10(brut));
  const reduit = brut / puissance;
  const facteur = reduit <= 1 ? 1 : reduit <= 2 ? 2 : reduit <= 2.5 ? 2.5 : reduit <= 5 ? 5 : 10;
  return facteur * puissance;
}

/**
 * Graduations rondes d'un axe de valeurs (environ `nombre`), qui encadrent toutes les valeurs.
 * Avec `zero`, l'axe part de zéro (barres) ; sinon il suit les données (courbes). Le domaine de
 * l'axe va de la première à la dernière graduation : la position d'un point est calculable
 * (étiquettes directes en bout de courbe).
 */
export function graduations(
  valeurs: readonly (number | null)[],
  nombre = 5,
  zero = false,
): number[] {
  const finies = valeurs.filter((v): v is number => v !== null && Number.isFinite(v));
  let min = finies.length > 0 ? Math.min(...finies) : 0;
  let max = finies.length > 0 ? Math.max(...finies) : 1;
  if (zero) {
    min = Math.min(0, min);
    max = Math.max(0, max);
  }
  if (min === max) {
    const ecart = Math.abs(min) || 1;
    min -= ecart / 2;
    max += ecart / 2;
  }
  const pas = pasRond((max - min) / Math.max(1, nombre - 1));
  const debut = Math.floor(min / pas) * pas;
  const fin = Math.ceil(max / pas) * pas;
  const ticks: number[] = [];
  for (let v = debut; v <= fin + pas / 2; v += pas) ticks.push(Number(v.toPrecision(12)));
  return ticks;
}

/**
 * Graduations rondes en nombre imposé (`nombre`, deux au moins), qui encadrent toutes les
 * valeurs : le second axe d'un graphique à deux axes a autant de graduations que le premier, et
 * chacune tombe sur une ligne du quadrillage. L'axe suit les données (il ne part pas de zéro).
 */
export function graduationsAlignees(valeurs: readonly (number | null)[], nombre: number): number[] {
  const finies = valeurs.filter((v): v is number => v !== null && Number.isFinite(v));
  let min = finies.length > 0 ? Math.min(...finies) : 0;
  let max = finies.length > 0 ? Math.max(...finies) : 1;
  if (min === max) {
    const ecart = Math.abs(min) || 1;
    min -= ecart / 2;
    max += ecart / 2;
  }
  const intervalles = Math.max(1, Math.round(nombre) - 1);
  let pas = pasRond((max - min) / intervalles);
  let debut = Math.floor(min / pas) * pas;
  // Le pas rond le plus petit qui couvre `max` en `intervalles` pas depuis `debut`.
  for (let essai = 0; essai < 60 && debut + intervalles * pas < max - pas * 1e-9; essai++) {
    pas = pasRond(pas * 1.000001);
    debut = Math.floor(min / pas) * pas;
  }
  return Array.from({ length: intervalles + 1 }, (_, k) =>
    Number((debut + k * pas).toPrecision(12)),
  );
}

/**
 * Écarte des étiquettes verticales (positions en pixels) d'au moins `ecart`, en gardant leur
 * ordre et en restant entre `haut` et `bas`.
 */
export function ecarterEtiquettes(
  positions: readonly number[],
  ecart: number,
  haut: number,
  bas: number,
): number[] {
  const ordre = positions.map((y, i) => ({ y, i })).sort((a, b) => a.y - b.y);
  for (let k = 1; k < ordre.length; k++) {
    const precedent = ordre[k - 1];
    const courant = ordre[k];
    if (precedent && courant && courant.y - precedent.y < ecart) courant.y = precedent.y + ecart;
  }
  const dernier = ordre[ordre.length - 1];
  const debord = dernier ? Math.max(0, dernier.y - bas) : 0;
  for (const e of ordre) e.y = Math.max(haut, e.y - debord);
  const resultat = new Array<number>(positions.length);
  for (const e of ordre) resultat[e.i] = e.y;
  return resultat;
}

/**
 * Pas entre deux libellés affichés sur un axe de `nombre` catégories, pour que des libellés
 * d'environ `largeurLibelle` pixels tiennent sans se chevaucher dans `largeurDisponible`.
 */
/** Spec 87 : au-delà de ce nombre de barres dessinées, aucune valeur écrite (illisibles). */
export const MAX_VALEURS_ECRITES = 24;

export function pasLibelles(
  nombre: number,
  largeurDisponible: number,
  largeurLibelle: number,
): number {
  const tiennent = Math.max(1, Math.floor(largeurDisponible / Math.max(1, largeurLibelle)));
  return Math.max(1, Math.ceil(nombre / tiennent));
}

/** Identifiant d'analyse lisible : `ventes_par-region` devient « Ventes par region ». */
export function analyseLisible(id: string): string {
  const texte = id.replace(/[_-]+/g, " ").trim();
  return texte.charAt(0).toUpperCase() + texte.slice(1);
}

/**
 * En-têtes des graphiques d'une preuve. Seul : la mesure de la diapositive, ou le nom de sa
 * série unique. À deux : la mesure est la même des deux côtés (elle est portée par la
 * diapositive), donc quand les en-têtes se confondent ou manquent, chaque graphique prend son
 * `libelle` (description de l'analyse), sinon le nom lisible de son analyse. Un en-tête qui n'est
 * que l'identifiant brut de l'analyse (nom de série repris de l'id) ne compte pas comme distinct.
 */
export function entetesGraphiques(
  graphiques: readonly { analyse: string; noms: readonly string[]; libelle?: string | null }[],
  mesure: string | null,
): (string | null)[] {
  const bases = graphiques.map((g) => mesure ?? (g.noms.length === 1 ? (g.noms[0] ?? null) : null));
  if (graphiques.length < 2) return bases;
  const distincts =
    new Set(bases).size === bases.length &&
    !bases.includes(null) &&
    bases.every((base, i) => base !== graphiques[i]?.analyse);
  if (distincts) return bases;
  // Une description qui répète l'id de l'analyse n'apprend rien : elle compte pour absente.
  const libelles = graphiques.map((g) => {
    const libelle = g.libelle?.trim();
    return libelle && libelle !== g.analyse ? libelle : analyseLisible(g.analyse);
  });
  // Deux analyses de même description : leurs noms, pour que le lecteur les distingue.
  return new Set(libelles).size === libelles.length
    ? libelles
    : graphiques.map((g) => analyseLisible(g.analyse));
}

/**
 * Largeur moyenne d'un caractère (environ 0,55 em) d'un texte d'axe (`slide-axis`, 16 px :
 * graduations, catégories, légende) et d'une valeur écrite (`slide-value`, 18 px, graisse 500).
 */
export const CARACTERE_GRADUATION = 8.8;
export const CARACTERE_ETIQUETTE = 9.9;

/**
 * Largeur à réserver pour le plus long des libellés, estimée d'après son nombre de caractères
 * (sans mesurer le texte) : `marge` en plus, bornée entre `plancher` et `plafond`.
 */
export function largeurPourLibelles(
  libelles: readonly string[],
  largeurCaractere: number,
  marge: number,
  plancher: number,
  plafond: number,
): number {
  const plusLong = libelles.reduce((max, libelle) => Math.max(max, [...libelle].length), 0);
  const largeur = Math.ceil(plusLong * largeurCaractere + marge);
  return Math.min(plafond, Math.max(plancher, largeur));
}

/**
 * Largeur de l'axe des valeurs d'après ses graduations déjà formatées. Recharts écarte la
 * graduation de 8 px du bord de l'axe : la marge couvre ce retrait et une réserve.
 */
export function largeurAxeValeurs(libelles: readonly string[]): number {
  return largeurPourLibelles(libelles, CARACTERE_GRADUATION, 16, 40, 120);
}

/** Place à droite d'un graphique en barres pour les valeurs écrites en bout de barre. */
export function margeEtiquettesBarres(libelles: readonly string[]): number {
  return largeurPourLibelles(libelles, CARACTERE_ETIQUETTE, 12, 8, 180);
}

/** Coupe un libellé d'axe à `max` caractères (points de suspension) ; entier au survol. */
export function tronquer(texte: string, max: number): string {
  const caracteres = [...texte];
  if (caracteres.length <= max) return texte;
  return `${caracteres
    .slice(0, Math.max(1, max - 1))
    .join("")
    .trimEnd()}…`;
}

/**
 * Libellé d'axe sur deux lignes au plus de `max` caractères : coupé entre deux mots, la seconde
 * ligne tronquée si le reste ne tient pas. Un mot seul trop long est tronqué sur la première.
 */
export function deuxLignes(texte: string, max: number): string[] {
  if ([...texte].length <= max) return [texte];
  const mots = texte.split(/\s+/).filter(Boolean);
  let premiere = "";
  let k = 0;
  while (k < mots.length) {
    const essai = premiere ? `${premiere} ${mots[k]}` : (mots[k] ?? "");
    if ([...essai].length > max) break;
    premiere = essai;
    k++;
  }
  if (!premiere) return [tronquer(texte, max)];
  const reste = mots.slice(k).join(" ");
  return reste ? [premiere, tronquer(reste, max)] : [premiere];
}

/** Index du dernier point non nul d'une série (étiquette directe en bout de courbe), ou -1. */
export function dernierPoint(valeurs: readonly (number | null)[]): number {
  for (let i = valeurs.length - 1; i >= 0; i--)
    if (valeurs[i] !== null && valeurs[i] !== undefined) return i;
  return -1;
}
