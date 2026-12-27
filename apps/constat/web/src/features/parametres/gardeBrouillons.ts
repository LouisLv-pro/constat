// Spec 48 : garde des brouillons dans les Paramètres (point dans le rail, boîte de confirmation
// Enregistrer / Abandonner / Annuler, avertissement navigateur à la fermeture).

export const RUBRIQUES_GARDEES = [
  "donnees",
  "glossaire",
  "metriques",
  "contexte-metier",
  "connaissances",
  "skills",
  "agents",
  "memoire",
  "general",
] as const;

/**
 * Clé de la déclaration de la seule fiche de source, dans la rubrique Données : changer de source
 * ne doit tester (ni abandonner) que la fiche, pas le calendrier du projet qui reste monté.
 */
export const DECLARATION_SOURCE = "donnees:source";

export type ActionSortie =
  { type: "rubrique"; cible: string } | { type: "fermer" } | { type: "projet"; cible: string };

export interface DeclarationBrouillon {
  modifie: boolean;
  enregistrer: () => Promise<boolean>;
  abandonner?: () => void;
}

export interface BoiteBrouillon {
  rubrique: string;
  action: ActionSortie;
}

export interface GardeBrouillons {
  declarerBrouillon: (rubrique: string, declaration: DeclarationBrouillon) => void;
  aPointDansLeRail: (rubrique: string) => boolean;
  aSaisieNonEnregistree: () => boolean;
  demanderSortie: (rubriqueCourante: string, action: ActionSortie, executer: () => void) => boolean;
  boiteOuverte: () => BoiteBrouillon | null;
  annuler: () => void;
  abandonner: () => void;
  enregistrer: () => Promise<boolean>;
}

export interface EvenementFermeture {
  preventDefault: () => void;
  returnValue: string;
}

interface Attente {
  rubrique: string;
  action: ActionSortie;
  executer: () => void;
}

/** Contrôleur pur de la garde des brouillons pour la fenêtre Paramètres. */
export function creerGardeBrouillons(surChangement?: () => void): GardeBrouillons {
  const declarations = new Map<string, DeclarationBrouillon>();
  let attente: Attente | null = null;

  function notifier() {
    surChangement?.();
  }

  function rubriqueBloquante(rubriqueCourante: string, action: ActionSortie): string | null {
    if (action.type === "rubrique") {
      if (action.cible === rubriqueCourante) return null;
      return declarations.get(rubriqueCourante)?.modifie ? rubriqueCourante : null;
    }
    if (declarations.get(rubriqueCourante)?.modifie) return rubriqueCourante;
    for (const [rubrique, decl] of declarations.entries()) {
      if (decl.modifie) return rubrique;
    }
    return null;
  }

  return {
    declarerBrouillon(rubrique, declaration) {
      const precedente = declarations.get(rubrique);
      const changee = (precedente?.modifie ?? false) !== declaration.modifie;
      declarations.set(rubrique, declaration);
      if (changee) notifier();
    },

    aPointDansLeRail(rubrique) {
      return declarations.get(rubrique)?.modifie === true;
    },

    aSaisieNonEnregistree() {
      for (const decl of declarations.values()) {
        if (decl.modifie) return true;
      }
      return false;
    },

    demanderSortie(rubriqueCourante, action, executer) {
      const bloquante = rubriqueBloquante(rubriqueCourante, action);
      if (bloquante === null) {
        executer();
        return true;
      }
      attente = { rubrique: bloquante, action, executer };
      notifier();
      return false;
    },

    boiteOuverte() {
      return attente ? { rubrique: attente.rubrique, action: attente.action } : null;
    },

    annuler() {
      if (attente === null) return;
      attente = null;
      notifier();
    },

    abandonner() {
      if (attente === null) return;
      const { rubrique, executer } = attente;
      const decl = declarations.get(rubrique);
      decl?.abandonner?.();
      if (decl) declarations.set(rubrique, { ...decl, modifie: false });
      attente = null;
      notifier();
      executer();
    },

    async enregistrer() {
      if (attente === null) return false;
      const { rubrique, executer } = attente;
      const decl = declarations.get(rubrique);
      if (!decl) {
        attente = null;
        notifier();
        executer();
        return true;
      }
      let reussi: boolean;
      try {
        reussi = await decl.enregistrer();
      } catch {
        reussi = false;
      }
      if (!reussi) {
        attente = null;
        notifier();
        return false;
      }
      const courante = declarations.get(rubrique);
      if (courante) declarations.set(rubrique, { ...courante, modifie: false });
      attente = null;
      notifier();
      executer();
      return true;
    },
  };
}

/**
 * Fusionne deux déclarations d'une même rubrique (la garde n'en connaît qu'une) : modifiée si
 * l'une l'est, enregistrement des deux modifiées (réussi seulement si les deux réussissent),
 * abandon des deux.
 */
export function fusionnerDeclarations(
  a: DeclarationBrouillon,
  b: DeclarationBrouillon,
): DeclarationBrouillon {
  return {
    modifie: a.modifie || b.modifie,
    enregistrer: async () => {
      const ra = a.modifie ? await a.enregistrer() : true;
      const rb = b.modifie ? await b.enregistrer() : true;
      return ra && rb;
    },
    abandonner: () => {
      if (a.modifie) a.abandonner?.();
      if (b.modifie) b.abandonner?.();
    },
  };
}

/** Déclenche l'avertissement natif du navigateur seulement quand un brouillon existe. */
export function gererFermetureNavigateur(
  aBrouillon: boolean,
  evenement: EvenementFermeture,
): boolean {
  if (!aBrouillon) return false;
  evenement.preventDefault();
  evenement.returnValue = "";
  return true;
}
