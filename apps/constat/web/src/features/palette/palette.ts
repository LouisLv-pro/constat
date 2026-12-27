// Spec 43 : logique pure de la palette de commandes (recherche sans casse ni accent, classement
// en quatre rangs + récence + ordre alphabétique, groupage, contrôleur clavier et retour du focus).
import { normaliser } from "@/features/parametres/rubriques";

export const MAX_RESULTATS = 50;
const MAX_RECENTS_OUVERTURE = 10;

export type CategoriePalette = "commande" | "projet-ouvert" | "parametres" | "autre-projet";

export interface EntreePalette {
  id: string;
  libelle: string;
  groupe: string;
  categorie: CategoriePalette;
  motsCles: readonly string[];
  raccourci?: string | null;
  lancer: () => void;
}

export interface GroupePalette {
  titre: string;
  entrees: EntreePalette[];
}

export interface Focusable {
  focus: () => void;
}

export interface EtatPalette {
  ouverte: boolean;
  requete: string;
  indexActif: number;
}

export interface ControleurPalette {
  etat: () => EtatPalette;
  ouvrir: (focusAvant: Focusable | null) => void;
  saisir: (requete: string) => void;
  deplacer: (delta: 1 | -1, total: number) => void;
  /** Règle l'index actif (survol de la souris), borné à `[0, total - 1]`. */
  definirIndex: (index: number, total: number) => void;
  valider: (resultats: readonly EntreePalette[]) => boolean;
  fermer: () => void;
}

function rangCorrespondance(entree: EntreePalette, requeteNorm: string): number | null {
  const libelleNorm = normaliser(entree.libelle);
  if (libelleNorm.startsWith(requeteNorm)) return 0;

  // Un mot entre parenthèses (« Contexte (Paramètres) ») précise le libellé : il ne compte pas
  // comme début de mot, la saisie y « figure » seulement.
  const mots = libelleNorm.replace(/\([^)]*\)?/g, " ").split(/[\s\-_/.,:;()]+/);
  if (mots.some((mot) => mot.startsWith(requeteNorm))) return 1;

  if (libelleNorm.includes(requeteNorm)) return 2;

  if (entree.motsCles.some((mc) => normaliser(mc).includes(requeteNorm))) return 3;

  return null;
}

/**
 * Filtre et classe les entrées de la palette (au plus 50 résultats).
 * Requête vide : jusqu'à 10 objets récents (dans l'ordre de `recents`), puis les commandes.
 * Requête non vide : 4 rangs (début du libellé > début de mot > contenu > mot-clé), puis récence,
 * puis ordre alphabétique.
 */
export function rechercherPalette(
  entrees: readonly EntreePalette[],
  requete: string,
  recents: readonly string[] = [],
): EntreePalette[] {
  const requeteNorm = normaliser(requete);
  if (!requeteNorm) {
    const parId = new Map<string, EntreePalette>();
    for (const entree of entrees) parId.set(entree.id, entree);

    const sortie: EntreePalette[] = [];
    const vus = new Set<string>();
    let nbRecents = 0;
    for (const id of recents) {
      if (nbRecents >= MAX_RECENTS_OUVERTURE) break;
      if (vus.has(id)) continue;
      const trouve = parId.get(id);
      if (!trouve) continue;
      sortie.push(trouve);
      vus.add(id);
      nbRecents += 1;
    }
    for (const entree of entrees) {
      if (sortie.length >= MAX_RESULTATS) break;
      if (entree.categorie !== "commande" || vus.has(entree.id)) continue;
      sortie.push(entree);
      vus.add(entree.id);
    }
    return sortie.slice(0, MAX_RESULTATS);
  }

  const rangRecent = new Map<string, number>();
  recents.forEach((id, index) => {
    if (!rangRecent.has(id)) rangRecent.set(id, index);
  });

  const correspondances: { entree: EntreePalette; rang: number; recent: number }[] = [];
  for (const entree of entrees) {
    const rang = rangCorrespondance(entree, requeteNorm);
    if (rang === null) continue;
    correspondances.push({
      entree,
      rang,
      recent: rangRecent.get(entree.id) ?? Number.POSITIVE_INFINITY,
    });
  }

  correspondances.sort((a, b) => {
    if (a.rang !== b.rang) return a.rang - b.rang;
    if (a.recent !== b.recent) return a.recent - b.recent;
    const cmp = a.entree.libelle.localeCompare(b.entree.libelle, "fr", { sensitivity: "base" });
    return cmp !== 0 ? cmp : a.entree.id.localeCompare(b.entree.id);
  });

  return correspondances.slice(0, MAX_RESULTATS).map((c) => c.entree);
}

/**
 * Regroupe les résultats en sections non vides :
 * - palette vide : « Récents », puis « Commandes » ;
 * - recherche : « Commandes », « Projet ouvert », « Paramètres », puis « Autres projets ».
 */
export function grouperPalette(
  resultats: readonly EntreePalette[],
  options: { vide: boolean; recents?: readonly string[] },
): GroupePalette[] {
  if (options.vide) {
    const ensembleRecents = new Set(options.recents ?? []);
    const entreesRecentes = resultats.filter((e) => ensembleRecents.has(e.id));
    const entreesCommandes = resultats.filter(
      (e) => !ensembleRecents.has(e.id) && e.categorie === "commande",
    );
    return [
      { titre: "Récents", entrees: entreesRecentes },
      { titre: "Commandes", entrees: entreesCommandes },
    ].filter((g) => g.entrees.length > 0);
  }

  const groupes: GroupePalette[] = [
    { titre: "Commandes", entrees: resultats.filter((e) => e.categorie === "commande") },
    { titre: "Projet ouvert", entrees: resultats.filter((e) => e.categorie === "projet-ouvert") },
    { titre: "Paramètres", entrees: resultats.filter((e) => e.categorie === "parametres") },
    { titre: "Autres projets", entrees: resultats.filter((e) => e.categorie === "autre-projet") },
  ];
  return groupes.filter((g) => g.entrees.length > 0);
}

/** Machine d'état pure de la palette (ouverture, saisie, flèches, Entrée, Échap avec focus). */
export function creerControleurPalette(): ControleurPalette {
  let ouverte = false;
  let requete = "";
  let indexActif = 0;
  let focusPrecedent: Focusable | null = null;

  return {
    etat: () => ({ ouverte, requete, indexActif }),

    ouvrir(focusAvant) {
      if (!ouverte) focusPrecedent = focusAvant;
      ouverte = true;
      requete = "";
      indexActif = 0;
    },

    saisir(nouvelleRequete) {
      requete = nouvelleRequete;
      indexActif = 0;
    },

    deplacer(delta, total) {
      if (total <= 0) {
        indexActif = 0;
        return;
      }
      indexActif = (indexActif + delta + total) % total;
    },

    definirIndex(index, total) {
      indexActif = total <= 0 ? 0 : Math.min(Math.max(Math.trunc(index), 0), total - 1);
    },

    valider(resultats) {
      if (!ouverte || resultats.length === 0) return false;
      const cible = resultats[indexActif] ?? resultats[0];
      if (!cible) return false;
      ouverte = false;
      requete = "";
      indexActif = 0;
      focusPrecedent = null;
      cible.lancer();
      return true;
    },

    fermer() {
      if (!ouverte) return;
      ouverte = false;
      requete = "";
      indexActif = 0;
      const aRendre = focusPrecedent;
      focusPrecedent = null;
      aRendre?.focus();
    },
  };
}
