// Spec 34 : filtrage du sélecteur de modèle et marqueur pour un projet sensible.

export const MARQUEUR_PROJET_SENSIBLE = "Projet sensible : modèle local seulement";

export interface ModeleSelecteurLocal {
  id: string;
  nom: string;
  locale?: boolean;
  /** Faux : modèle désactivé (spec 60), absent des sélecteurs. */
  actif?: boolean;
  /** Spec 73 : faux, fournisseur non connecté ou modèle désactivé ; absent : disponible. */
  disponible?: boolean;
  capacites_inconnues?: boolean;
  capacites?: { appel_outils?: boolean | null } | null;
}

export interface EtatAucunLocal {
  phrase: string;
  /** Spec 73 : le lien mène à Fournisseurs (avant : Modèles). */
  rubrique: "fournisseurs";
}

/** Dans un projet sensible, seuls les modèles d'une connexion locale sont proposés, dans l'ordre. */
export function modelesPourSelecteur<M extends ModeleSelecteurLocal>(
  modeles: M[],
  sensible: boolean,
): M[] {
  const actifs = modeles.filter((m) => m.actif !== false);
  if (!sensible) return actifs;
  return actifs.filter((m) => m.locale === true);
}

/**
 * Quand un projet sensible n'a aucun modèle local disponible, rend la phrase explicative et l'id
 * de la rubrique Fournisseurs des Paramètres (spec 73).
 */
export function etatAucunModeleLocal(
  modeles: ModeleSelecteurLocal[],
  sensible: boolean,
): EtatAucunLocal | null {
  if (!sensible) return null;
  const utilisable = (m: ModeleSelecteurLocal) =>
    m.locale === true && m.disponible !== false && m.actif !== false;
  if (modeles.some(utilisable)) return null;
  return {
    phrase:
      "Aucun modèle local n'est déclaré pour ce projet sensible. Déclare une connexion locale pour continuer.",
    rubrique: "fournisseurs",
  };
}
