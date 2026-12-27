// Spec 33 et spec 73 : logique pure du sélecteur de modèle dans la conversation.

import { normaliser } from "@/features/parametres/rubriques";
import { formatPrix } from "@/lib/format";

export type OrigineModele = "agent" | "fil" | "projet" | "defaut";

export interface FournisseurModele {
  id: string;
  nom: string;
}

export interface ModelePourSelecteur {
  id: string;
  nom: string;
  statut?: "courant" | "ancien";
  prix?: { entree: number; sortie: number; cache_lu?: number } | null;
  cache?: "explicite" | "automatique" | "aucun";
  capacites_inconnues: boolean;
  capacites?: { appel_outils?: boolean | null } | null;
  /** Faux : modèle désactivé (spec 60) ; absent : actif. */
  actif?: boolean;
  locale?: boolean;
  fournisseur: FournisseurModele;
  disponible: boolean;
  /** Si indisponible : « clé absente », « clé refusée », « modèle désactivé », « fournisseur retiré ». */
  raison?: string | null;
  /** Faux : hors de la liste fixée par `CONSTAT_MODELES_PERMIS` (spec 60) ; absent : permis. */
  permis?: boolean;
}

export interface OptionSelecteur {
  id: string;
  nom: string;
  /** « 3 / 15 $ », ou "" sans prix. */
  prix: string;
  grise: boolean;
  mention: string | null;
  retenu: boolean;
}

export interface GroupeSelecteur {
  fournisseur: FournisseurModele;
  locale: boolean;
  modeles: OptionSelecteur[];
}

export interface NiveauxModele {
  agent?: string | null;
  fil?: string | null;
  projet?: string | null;
  defaut: string;
}

const LIBELLES_ORIGINE: Record<OrigineModele, string> = {
  agent: "Choisi par l'agent",
  fil: "Choisi pour ce fil",
  projet: "Modèle du projet",
  defaut: "Modèle par défaut",
};

function nonVide(valeur: string | null | undefined): valeur is string {
  return typeof valeur === "string" && valeur.trim() !== "";
}

/**
 * Résout le modèle retenu et son origine, du plus fort au plus faible :
 * agent de l'utilisateur, fil, projet, défaut du harnais.
 */
export function origineModele(niveaux: NiveauxModele): { modele: string; origine: OrigineModele } {
  if (nonVide(niveaux.agent)) return { modele: niveaux.agent, origine: "agent" };
  if (nonVide(niveaux.fil)) return { modele: niveaux.fil, origine: "fil" };
  if (nonVide(niveaux.projet)) return { modele: niveaux.projet, origine: "projet" };
  return { modele: niveaux.defaut, origine: "defaut" };
}

/** Texte court affiché à côté du sélecteur pour indiquer d'où vient le modèle retenu. */
export function libelleOrigine(origine: OrigineModele): string {
  return LIBELLES_ORIGINE[origine];
}

/** Spec 73 : prix compact « 3 / 15 $ » (entrée / sortie par million de tokens), rien sans prix. */
function textePrix(prix: ModelePourSelecteur["prix"]): string {
  if (!prix) return "";
  return `${formatPrix.format(prix.entree)} / ${formatPrix.format(prix.sortie)} $`;
}

/** Grise un modèle dont le profil dit qu'il n'appelle pas d'outils, signale les capacités inconnues. */
function option(modele: ModelePourSelecteur, retenu: string | null): OptionSelecteur {
  const sansOutils = modele.capacites?.appel_outils === false;
  const mention = sansOutils
    ? "n'appelle pas d'outils"
    : modele.capacites_inconnues
      ? "capacités inconnues"
      : null;
  return {
    id: modele.id,
    nom: modele.nom,
    prix: textePrix(modele.prix),
    grise: sansOutils,
    mention,
    retenu: modele.id === retenu,
  };
}

/**
 * Spec 73 : les groupes du sélecteur, un par fournisseur, dans l'ordre de `lister_modeles` (celui
 * de la rubrique Fournisseurs). Ne garde que les modèles disponibles et actifs, locaux seulement
 * en projet sensible ; la recherche porte sur le nom, l'`id` et le nom du fournisseur, sans
 * accents ni casse. Un groupe sans modèle n'est pas rendu. Partagée avec les sélecteurs du projet
 * et d'un agent.
 */
export function groupesSelecteur(
  modeles: ModelePourSelecteur[],
  options: { sensible: boolean; recherche: string; retenu?: string | null },
): GroupeSelecteur[] {
  const cherche = normaliser(options.recherche);
  const correspond = (m: ModelePourSelecteur) =>
    cherche === "" ||
    [m.nom, m.id, m.fournisseur.nom].some((texte) => normaliser(texte).includes(cherche));
  const groupes = new Map<string, GroupeSelecteur>();
  for (const modele of modeles) {
    // `permis` : le serveur refuserait le modèle (liste fixée par l'environnement).
    if (!modele.disponible || modele.actif === false || modele.permis === false) continue;
    if (options.sensible && modele.locale !== true) continue;
    if (!correspond(modele)) continue;
    let groupe = groupes.get(modele.fournisseur.id);
    if (!groupe) {
      groupe = { fournisseur: modele.fournisseur, locale: modele.locale === true, modeles: [] };
      groupes.set(modele.fournisseur.id, groupe);
    }
    groupe.modeles.push(option(modele, options.retenu ?? null));
  }
  return [...groupes.values()];
}
