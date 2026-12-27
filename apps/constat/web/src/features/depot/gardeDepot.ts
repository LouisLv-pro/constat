// Spec 49, « Dépôt partout » : gardes pures de la zone de dépôt de la fenêtre.

/**
 * Un lâcher ne dépose rien quand un dépôt est déjà en cours ou qu'une boîte de dialogue est
 * ouverte (le fichier lâché derrière une modale n'est pas pour elle). L'événement est quand même
 * pris (`preventDefault`) pour que le navigateur n'ouvre pas le fichier.
 */
export function peutDeposer(etat: { occupe: boolean; dialogueOuvert: boolean }): boolean {
  return !etat.occupe && !etat.dialogueOuvert;
}

/**
 * Compteur `dragenter` / `dragleave` : un survol d'éléments imbriqués envoie une entrée et une
 * sortie par élément franchi. La sortie de la fenêtre (cible de sortie absente) vaut fin de
 * survol quel que soit le compte, qui peut avoir dérivé (élément retiré pendant le survol).
 */
export interface CompteurSurvol {
  entrer: () => void;
  /** Rend vrai quand le survol est fini (plus d'élément survolé, ou fenêtre quittée). */
  sortir: (fenetreQuittee: boolean) => boolean;
  reinitialiser: () => void;
}

export function creerCompteurSurvol(): CompteurSurvol {
  let compte = 0;
  return {
    entrer() {
      compte += 1;
    },
    sortir(fenetreQuittee) {
      compte = Math.max(0, compte - 1);
      if (fenetreQuittee) compte = 0;
      return compte === 0;
    },
    reinitialiser() {
      compte = 0;
    },
  };
}
