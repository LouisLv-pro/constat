// Spec 09, « État du tour » : attente, statut différé de 400 ms, annonces de la région `aria-live`.
// Aucun minuteur ici : le temps est un argument (`maintenant`, en millisecondes).

export const DELAI_STATUT_MS = 400;

/** « L'agent réfléchit » entre l'envoi et le premier morceau de réponse. */
export function textesAttente(etat: {
  enCours: boolean;
  premierMorceauRecu: boolean;
}): string | null {
  return etat.enCours && !etat.premierMorceauRecu ? "L'agent réfléchit" : null;
}

/**
 * Spec 106 : le même texte entre deux étapes, quand un outil a fini et que le modèle n'écrit pas encore.
 * À passer par le statut différé : entre deux étapes rapides, rien ne s'affiche.
 */
export function silenceDuTour(etat: {
  enCours: boolean;
  premierMorceauRecu: boolean;
  outilEnCours: boolean;
  ecrit: boolean;
}): string | null {
  const muet = etat.premierMorceauRecu && !etat.outilEnCours && !etat.ecrit;
  return etat.enCours && muet ? "L'agent réfléchit" : null;
}

export interface StatutDiffere {
  definir: (statut: string | null, maintenant: number) => void;
  visible: (maintenant: number) => string | null;
  /** Délai (ms) avant le prochain changement d'affichage, ou `null`. */
  prochainReveil: (maintenant: number) => number | null;
}

interface Fenetre {
  texte: string;
  debut: number;
  fin: number | null;
}

/**
 * Un statut n'apparaît qu'après `DELAI_STATUT_MS` d'attente et, une fois affiché, reste au moins
 * ce délai. Un statut retiré avant son apparition n'apparaît jamais.
 */
export function creerStatutDiffere(): StatutDiffere {
  let fenetre: Fenetre | null = null;

  // Instant où le statut apparaît, et celui où il disparaît (`null` : tant qu'il n'est pas retiré).
  function bornes(f: Fenetre): { apparait: number; disparait: number | null } | null {
    const apparait = f.debut + DELAI_STATUT_MS;
    if (f.fin === null) return { apparait, disparait: null };
    if (f.fin < apparait) return null;
    return { apparait, disparait: Math.max(f.fin, apparait + DELAI_STATUT_MS) };
  }

  function visible(maintenant: number): string | null {
    if (!fenetre) return null;
    const b = bornes(fenetre);
    if (!b || maintenant < b.apparait) return null;
    return b.disparait === null || maintenant < b.disparait ? fenetre.texte : null;
  }

  return {
    definir(statut, maintenant) {
      if (statut === null) {
        if (fenetre && fenetre.fin === null) fenetre = { ...fenetre, fin: maintenant };
        return;
      }
      if (fenetre && fenetre.fin === null && fenetre.texte === statut) return;
      // Un statut déjà affiché que remplace un autre : le suivant s'affiche sans nouvelle attente.
      const relais = visible(maintenant) !== null;
      fenetre = {
        texte: statut,
        debut: relais ? maintenant - DELAI_STATUT_MS : maintenant,
        fin: null,
      };
    },
    visible,
    prochainReveil(maintenant) {
      if (!fenetre) return null;
      const b = bornes(fenetre);
      if (!b) return null;
      if (maintenant < b.apparait) return b.apparait - maintenant;
      if (b.disparait !== null && maintenant < b.disparait) return b.disparait - maintenant;
      return null;
    },
  };
}

export interface EtatAnnonce {
  enCours: boolean;
  statut: string | null;
  validation: boolean;
  erreur: boolean;
  /** L'utilisateur a arrêté le tour. */
  arrete?: boolean;
}

/** Texte à annoncer dans la région `aria-live` quand l'état change, sinon `null`. */
export function annonceDeChangement(avant: EtatAnnonce, apres: EtatAnnonce): string | null {
  if (apres.erreur && !avant.erreur) return "Erreur";
  if (apres.validation && !avant.validation) return "Validation requise";
  if (apres.statut && apres.statut !== avant.statut) return apres.statut;
  if (avant.enCours && !apres.enCours && !apres.validation && !apres.erreur) {
    return apres.arrete ? "Tour arrêté" : "Réponse terminée";
  }
  return null;
}
