import { ErreurProjet } from "@/lib/projets";

/** Vrai seulement quand l'agent a répondu que le projet n'existe pas (pas quand il ne répond pas). */
export function projetInexistant(erreur: unknown): boolean {
  return erreur instanceof ErreurProjet && erreur.message.startsWith("Projet inconnu");
}
