// Spec 33 : confirmation avant un changement de modèle en cours de fil (vide le cache de prompt).

export interface RefModele {
  id: string;
  nom: string;
}

export interface AttenteChangementModele {
  titre: string;
  texte: string;
  ligne: string;
}

export interface ChangementModele {
  demander: (actuel: RefModele, cible: RefModele, messages: number) => void;
  annuler: () => void;
  confirmer: () => void;
  enAttente: () => AttenteChangementModele | null;
}

/** Ligne insérée dans le fil après un changement confirmé en cours de conversation. */
export function ligneChangement(nomActuel: string, nomCible: string): string {
  return `Modèle changé : ${nomActuel} → ${nomCible}`;
}

/**
 * Machine à états d'un changement de modèle : immédiat sur un fil vide, confirmé sur un fil déjà
 * commencé parce que le cache de prompt est perdu.
 */
export function creerChangementModele(
  appliquer: (id: string, ligne: string | null) => void,
): ChangementModele {
  let attente: { cibleId: string; infos: AttenteChangementModele } | null = null;

  return {
    demander(actuel, cible, messages) {
      if (actuel.id === cible.id) return;
      if (messages <= 0) {
        attente = null;
        appliquer(cible.id, null);
        return;
      }
      const ligne = ligneChangement(actuel.nom, cible.nom);
      attente = {
        cibleId: cible.id,
        infos: {
          titre: `Passer à ${cible.nom} ?`,
          texte:
            "Changer de modèle en cours de fil vide le cache de prompt : le prochain tour repartira de zéro.",
          ligne,
        },
      };
    },
    annuler() {
      attente = null;
    },
    confirmer() {
      if (!attente) return;
      const courant = attente;
      attente = null;
      appliquer(courant.cibleId, courant.infos.ligne);
    },
    enAttente() {
      return attente ? attente.infos : null;
    },
  };
}
