// Pont minimal entre la conversation courante (`Chat.tsx`) et la palette / les raccourcis
// globaux (`PilotagePalette.tsx`) : expose l'état utile du fil et ses actions sans ajouter de
// store global ni de prop-drilling dans `App.tsx`.
import { useEffect, useRef } from "react";

export interface EtatChatPalette {
  tourEnCours: boolean;
  fileNonVide: boolean;
  aDernierMessage: boolean;
}

export interface ActionsChatPalette {
  arreter: () => void;
  envoyerFile: () => void;
  reprendreDernier: () => void;
  basculerEtapes: () => void;
  insererSkill: (nom: string) => void;
  /**
   * Met un message prêt dans la saisie, devant le brouillon, sans l'envoyer (spec 112). `remplace` : le
   * début du brouillon qu'il remplace, s'il y est.
   */
  preparerMessage: (texte: string, remplace?: RegExp) => void;
}

const ETAT_VIDE: EtatChatPalette = {
  tourEnCours: false,
  fileNonVide: false,
  aDernierMessage: false,
};

let etatCourant: EtatChatPalette = ETAT_VIDE;
let actionsCourantes: ActionsChatPalette | null = null;
const ecouteurs = new Set<() => void>();

function notifier() {
  for (const ecouteur of ecouteurs) ecouteur();
}

export function lireEtatChat(): EtatChatPalette {
  return etatCourant;
}

export function lireActionsChat(): ActionsChatPalette | null {
  return actionsCourantes;
}

export function abonnerEtatChat(ecouteur: () => void): () => void {
  ecouteurs.add(ecouteur);
  return () => {
    ecouteurs.delete(ecouteur);
  };
}

/** Publie l'état et les actions de la conversation montée vers le registre global. */
export function usePontChat(etat: EtatChatPalette, actions: ActionsChatPalette): void {
  const refActions = useRef(actions);
  useEffect(() => {
    refActions.current = actions;
  });

  useEffect(() => {
    const delegue: ActionsChatPalette = {
      arreter: () => refActions.current.arreter(),
      envoyerFile: () => refActions.current.envoyerFile(),
      reprendreDernier: () => refActions.current.reprendreDernier(),
      basculerEtapes: () => refActions.current.basculerEtapes(),
      insererSkill: (nom) => refActions.current.insererSkill(nom),
      preparerMessage: (texte, remplace) => refActions.current.preparerMessage(texte, remplace),
    };
    actionsCourantes = delegue;
    return () => {
      if (actionsCourantes === delegue) actionsCourantes = null;
      etatCourant = ETAT_VIDE;
      notifier();
    };
  }, []);

  useEffect(() => {
    if (
      etatCourant.tourEnCours === etat.tourEnCours &&
      etatCourant.fileNonVide === etat.fileNonVide &&
      etatCourant.aDernierMessage === etat.aDernierMessage
    ) {
      return;
    }
    etatCourant = etat;
    notifier();
  }, [etat]);
}
