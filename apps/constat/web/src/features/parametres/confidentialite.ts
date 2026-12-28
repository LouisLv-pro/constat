// Spec 34 : liste de ce qui sort du poste et confirmation avant de démarquer un projet sensible.

export interface ConfigurationSorties {
  modele: {
    id: string;
    nom: string;
    fournisseur: string;
    locale: boolean;
  };
  langsmith: {
    actif: boolean;
    champsMasques: string[];
  };
  jev: {
    actif: boolean;
  };
}

export interface SortiePoste {
  service: string;
  detail: string;
}

export interface AttenteConfirmationSensibilite {
  titre: string;
  texte: string;
  sorties: SortiePoste[];
}

export interface BasculeSensibilite {
  demander: (actuel: boolean, cible: boolean, sorties: SortiePoste[]) => void;
  annuler: () => void;
  confirmer: () => void;
  enAttente: () => AttenteConfirmationSensibilite | null;
}

/** Liste les services qui reçoivent des données hors du poste hors mode sensible. */
export function sortiesDuPoste(configuration: ConfigurationSorties): SortiePoste[] {
  const sorties: SortiePoste[] = [];
  if (!configuration.modele.locale) {
    sorties.push({
      service: configuration.modele.fournisseur,
      detail: `Modèle ${configuration.modele.nom} (${configuration.modele.fournisseur}).`,
    });
  }
  if (configuration.langsmith.actif) {
    const masques =
      configuration.langsmith.champsMasques.length > 0
        ? `Champs masqués : ${configuration.langsmith.champsMasques.join(", ")}.`
        : "Aucun champ masqué.";
    sorties.push({
      service: "LangSmith",
      detail: `Traces des exécutions. ${masques}`,
    });
  }
  if (configuration.jev.actif) {
    sorties.push({
      service: "Jev",
      detail:
        "Décisions typées (garde de périmètre, choix des documents, polarité). Pour éviter un " +
        "doublon, Jev lit aussi des notes et des événements du projet.",
    });
  }
  return sorties;
}

/**
 * Passer en sensible s'applique tout de suite ; repasser en non sensible ouvre une confirmation
 * qui liste ce qui sortira du poste.
 */
export function creerBasculeSensibilite(
  appliquer: (sensible: boolean) => void,
): BasculeSensibilite {
  let attente: AttenteConfirmationSensibilite | null = null;

  return {
    demander(actuel, cible, sorties) {
      if (actuel === cible) return;
      if (cible) {
        attente = null;
        appliquer(true);
        return;
      }
      attente = {
        titre: "Retirer le mode projet sensible ?",
        texte:
          "En retirant le mode sensible, des échanges de ce projet pourront sortir du poste vers les services ci-dessous.",
        sorties: [...sorties],
      };
    },
    annuler() {
      attente = null;
    },
    confirmer() {
      if (!attente) return;
      attente = null;
      appliquer(false);
    },
    enAttente() {
      return attente;
    },
  };
}
