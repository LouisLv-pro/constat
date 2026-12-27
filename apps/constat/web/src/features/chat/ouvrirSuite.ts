// Spec 44 : ce que fait une suite qui ouvre le support. La suite ouvre le support (en confirmant
// d'abord s'il y a une édition à perdre), puis lui demande l'action : le panneau l'exécute lui-même,
// quel que soit l'affichage. Rien n'est envoyé à l'agent.
import type { ActionSupport } from "@/features/support/actionDemandee";
import type { ActionPanneau } from "./suggestions";

/** Action du panneau du support à demander pour chaque suite qui l'ouvre. */
export const ACTIONS_SUPPORT: Partial<Record<ActionPanneau, ActionSupport>> = {
  modifier_textes: "modifier_textes",
  voir_preuves: "voir_preuves",
  automatiser: "automatiser",
  voir_a_verifier: "voir_a_verifier",
};
