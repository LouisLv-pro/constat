// Spec 44 et 43 : une action demandée au panneau du support par une suite ou une commande de la
// palette. Le panneau l'exécute lui-même, quel que soit l'affichage (sous 560 px les contrôles
// sont repliés dans le menu « … » et un clic par libellé échouerait).

export type ActionSupport =
  "modifier_textes" | "voir_preuves" | "automatiser" | "voir_a_verifier" | "plein_ecran";

/** `n` change à chaque demande : redemander la même action la rejoue. */
export interface ActionDemandee {
  action: ActionSupport;
  n: number;
}

/**
 * Le support visé est déjà celui qui est affiché (rien à ouvrir ni à confirmer), à ouvrir, ou
 * absent (aucun support ouvert et aucun à ouvrir).
 */
export function ouvertureSupport(
  affiche: { support: string; version: number } | null,
  vise: { support: string; version: number } | null,
): "deja" | "ouvrir" | "rien" {
  if (vise === null) return affiche === null ? "rien" : "deja";
  if (affiche && affiche.support === vise.support && affiche.version === vise.version) {
    return "deja";
  }
  return "ouvrir";
}

export interface ConditionsAction {
  /** Le diaporama est lu (plein écran et modification en dépendent). */
  lecturePrete: boolean;
  /** La lecture des textes de la version est terminée (réussie ou non). */
  textesCharges: boolean;
  /** La version porte un `rejeu.json` : modifiable et automatisable. */
  textesDisponibles: boolean;
  enEdition: boolean;
  onglet: "diaporama" | "compte_rendu" | "preuves";
  enComparaison: boolean;
  aAvertissements: boolean;
}

export type DecisionAction = "executer" | "attendre" | "ignorer";

/** Le panneau se charge après la demande : attendre, ou exécuter, ou n'avoir rien à faire. */
export function decisionAction(action: ActionSupport, c: ConditionsAction): DecisionAction {
  switch (action) {
    case "voir_preuves":
      return c.onglet === "preuves" && !c.enComparaison ? "ignorer" : "executer";
    case "modifier_textes":
      if (!c.textesCharges || !c.lecturePrete) return "attendre";
      return c.textesDisponibles && !c.enEdition ? "executer" : "ignorer";
    case "automatiser":
      if (!c.textesCharges) return "attendre";
      return c.textesDisponibles ? "executer" : "ignorer";
    case "voir_a_verifier":
      if (!c.lecturePrete) return "attendre";
      return c.aAvertissements && !c.enComparaison ? "executer" : "ignorer";
    case "plein_ecran":
      if (!c.lecturePrete) return "attendre";
      // Specs 93 et 107 : depuis un autre onglet, le panneau ouvre d'abord le diaporama.
      return c.enComparaison ? "ignorer" : "executer";
  }
}
