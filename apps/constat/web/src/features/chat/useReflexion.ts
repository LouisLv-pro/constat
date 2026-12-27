import { useCallback, useState } from "react";
import {
  ecrireReflexion,
  estNiveauReflexion,
  etatLocal,
  lireReflexion,
  modifierEtatLocal,
  type NiveauReflexion,
} from "@/lib/etatInterface";
import { niveauApresChangement } from "./reflexion";

interface Entree {
  /** Modèle retenu pour le tour (agent, fil, projet, défaut), ou `null` tant que le catalogue manque. */
  modele: string | null;
  /** Niveaux déclarés par ce modèle. */
  niveaux: readonly string[];
  /** Niveau gardé dans l'état du fil : `undefined` s'il n'en a jamais porté, `null` pour Auto. */
  valeurFil: string | null | undefined;
  /** Faux tant que le fil se charge ou que le catalogue manque. */
  pret: boolean;
}

interface EtatNiveau {
  modele: string;
  niveau: NiveauReflexion | null;
}

/**
 * Niveau de réflexion de la conversation (spec 61). À l'ouverture : celui du fil, sinon le dernier
 * niveau choisi pour ce modèle sur le poste. À chaque changement du modèle retenu : règle de
 * `niveauApresChangement`. Un choix est gardé par modèle dans l'état d'interface.
 */
export function useReflexion({ modele, niveaux, valeurFil, pret }: Entree) {
  const [etat, setEtat] = useState<EtatNiveau | null>(null);

  // Ajustement pendant le rendu (modèle retenu changé) : pas d'effet, pas de rendu intermédiaire.
  if (pret && modele !== null && etat?.modele !== modele) {
    let niveau: NiveauReflexion | null;
    if (etat === null && valeurFil !== undefined) {
      niveau = niveauApresChangement({
        courant: estNiveauReflexion(valeurFil) ? valeurFil : null,
        niveaux,
        memorise: null,
      });
    } else {
      niveau = niveauApresChangement({
        courant: etat?.niveau ?? null,
        niveaux,
        memorise: lireReflexion(etatLocal(), modele),
      });
    }
    setEtat({ modele, niveau });
  }

  const niveau = etat !== null && etat.modele === modele ? etat.niveau : null;

  const choisir = useCallback(
    (suivant: NiveauReflexion | null) => {
      if (modele === null) return;
      setEtat({ modele, niveau: suivant });
      modifierEtatLocal((e) => ecrireReflexion(e, modele, suivant));
    },
    [modele],
  );

  // Résolu : le niveau vaut pour le modèle retenu. Sinon l'envoi ne pose pas la clé `raisonnement`.
  const resolu = etat !== null && etat.modele === modele;

  return { niveau, choisir, resolu };
}
