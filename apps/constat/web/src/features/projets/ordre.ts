// Spec 70, décision 0020 : ordre à la main des lignes épinglées. Une clé d'ordre est une chaîne
// base 62 (`0-9A-Za-z`, ordre des octets) ; placer une ligne entre deux voisines calcule une clé
// strictement entre les leurs, donc un déplacement n'écrit qu'une ligne. Logique pure.

const CHIFFRES = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";
const FORMAT = /^[0-9A-Za-z]{1,64}$/;

export interface LigneOrdonnable {
  id: string;
  epingle?: boolean;
  ordre?: string;
}

export interface EcritureOrdre {
  id: string;
  ordre: string;
}

function rang(caractere: string | undefined): number {
  return caractere === undefined ? 0 : CHIFFRES.indexOf(caractere);
}

/**
 * Milieu de `a` (chaîne, éventuellement vide) et `b` (`null` : pas de borne haute), vus comme des
 * fractions base 62. Ne rend jamais une clé finie par `0` : on ne pourrait rien placer juste avant.
 */
function milieu(a: string, b: string | null): string {
  if (b !== null) {
    // Préfixe commun, `a` complété par des zéros.
    let n = 0;
    while (n < b.length && (a[n] ?? "0") === b[n]) n++;
    if (n === b.length) throw new Error("Aucune clé possible entre ces deux bornes.");
    if (n > 0) return b.slice(0, n) + milieu(a.slice(n), b.slice(n));
  }
  const bas = rang(a[0]);
  const haut = b === null ? CHIFFRES.length : rang(b[0]);
  if (haut - bas > 1) return CHIFFRES[Math.round((bas + haut) / 2)] ?? "V";
  // Chiffres voisins : on garde celui du bas et on descend d'un rang.
  if (b !== null && b.length > 1) return b.slice(0, 1);
  return (CHIFFRES[bas] ?? "0") + milieu(a.slice(1), null);
}

/** Clé strictement entre `avant` et `apres` (absente : pas de borne) ; lève si `avant >= apres`. */
export function cleEntre(avant?: string, apres?: string): string {
  for (const borne of [avant, apres]) {
    if (borne !== undefined && !FORMAT.test(borne))
      throw new Error(`Clé d'ordre invalide : ${borne}`);
  }
  if (avant !== undefined && apres !== undefined && avant >= apres) {
    throw new Error(`Bornes d'ordre inversées : ${avant} >= ${apres}`);
  }
  const cle = milieu(avant ?? "", apres ?? null);
  if (cle.length > 64) throw new Error("Clé d'ordre trop longue.");
  return cle;
}

function comparerTexte(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * Décision 0020, point 3 : épinglées par `ordre` croissant (ordre des octets), épinglées sans
 * `ordre` ensuite par activité décroissante, puis les autres par activité décroissante.
 * Rend une nouvelle liste.
 */
export function trierLignes<T extends LigneOrdonnable>(
  lignes: readonly T[],
  activite: (ligne: T) => string,
): T[] {
  const parActivite = (a: T, b: T) => comparerTexte(activite(b), activite(a));
  const epinglees = lignes.filter((l) => l.epingle === true);
  const avecOrdre = epinglees
    .filter((l) => l.ordre !== undefined)
    .sort((a, b) => comparerTexte(a.ordre ?? "", b.ordre ?? ""));
  const sansOrdre = epinglees.filter((l) => l.ordre === undefined).sort(parActivite);
  const autres = lignes.filter((l) => l.epingle !== true).sort(parActivite);
  return [...avecOrdre, ...sansOrdre, ...autres];
}

/** Au-delà, un déplacement renumérote tout le groupe plutôt que d'allonger encore la clé. */
export const LONGUEUR_RENUMEROTATION = 32;

function cleOuRien(avant?: string, apres?: string): string | null {
  try {
    return cleEntre(avant, apres);
  } catch {
    return null;
  }
}

/**
 * Écritures pour que `epinglees` (déjà dans le nouvel ordre voulu) soient affichées ainsi. Si
 * toutes les autres ont une clé, seule `id` en reçoit une, entre ses deux voisines. Sinon
 * (décision 0020, point 5), toutes reçoivent une clé, une fois pour toutes. De même quand la clé
 * dépasserait `LONGUEUR_RENUMEROTATION` caractères ou qu'aucune ne tient entre les voisines.
 */
export function ecrituresOrdre(epinglees: readonly LigneOrdonnable[], id: string): EcritureOrdre[] {
  const position = epinglees.findIndex((l) => l.id === id);
  if (position < 0) return [];
  const autres = epinglees.filter((l) => l.id !== id);
  if (autres.every((l) => l.ordre !== undefined)) {
    const avant = epinglees[position - 1]?.ordre;
    const apres = epinglees[position + 1]?.ordre;
    // Les voisines sont dans l'ordre de leurs clés : sinon on renumérote toute la liste.
    if (avant === undefined || apres === undefined || avant < apres) {
      const cle = cleOuRien(avant, apres);
      // Clé trop longue, ou plus de place entre les voisines : on renumérote le groupe.
      if (cle !== null && cle.length <= LONGUEUR_RENUMEROTATION) return [{ id, ordre: cle }];
    }
  }
  const ecritures: EcritureOrdre[] = [];
  let precedente: string | undefined;
  for (const ligne of epinglees) {
    precedente = cleEntre(precedente);
    ecritures.push({ id: ligne.id, ordre: precedente });
  }
  return ecritures;
}

/** Déplace `id` à la position `cible` de la liste (bornée). */
export function deplacer<T extends { id: string }>(
  lignes: readonly T[],
  id: string,
  cible: number,
): T[] {
  const ligne = lignes.find((l) => l.id === id);
  if (!ligne) return [...lignes];
  const reste = lignes.filter((l) => l.id !== id);
  const borne = Math.max(0, Math.min(cible, reste.length));
  return [...reste.slice(0, borne), ligne, ...reste.slice(borne)];
}

/**
 * Monter (`-1`) ou Descendre (`1`) une épinglée : `epinglees` dans l'ordre affiché. Rend la seule
 * écriture à faire, ou `null` si la ligne est déjà au bord (ou inconnue).
 */
export function deplacement(
  epinglees: readonly LigneOrdonnable[],
  id: string,
  sens: -1 | 1,
): EcritureOrdre | null {
  const position = epinglees.findIndex((l) => l.id === id);
  if (position < 0) return null;
  const cible = position + sens;
  if (cible < 0 || cible >= epinglees.length) return null;
  return ecrituresOrdre(deplacer(epinglees, id, cible), id).find((e) => e.id === id) ?? null;
}

/** Écritures complètes d'un déplacement d'une position (migration comprise), vide au bord. */
export function ecrituresDeplacement(
  epinglees: readonly LigneOrdonnable[],
  id: string,
  sens: -1 | 1,
): EcritureOrdre[] {
  const position = epinglees.findIndex((l) => l.id === id);
  const cible = position + sens;
  if (position < 0 || cible < 0 || cible >= epinglees.length) return [];
  return ecrituresOrdre(deplacer(epinglees, id, cible), id);
}
