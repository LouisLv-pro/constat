// Spec 09, « Réessayer » : le message de l'utilisateur du tour en échec est déjà dans le fil
// (seule la réponse manque). Le tour repart donc sans `messages` : aucun doublon dans le fil.
// Les autres clés d'entrée sont celles de l'envoi ordinaire.

export interface EntreeReessayer {
  projet: string;
  /** `null` rétablit l'analyste par défaut. */
  agent_utilisateur: string | null;
}

export function entreeReessayer(projet: string, agentUtilisateur: string | null): EntreeReessayer {
  return { projet, agent_utilisateur: agentUtilisateur };
}
