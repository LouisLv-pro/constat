// Agent de l'utilisateur dans la conversation (spec 20) : fonctions pures.

/** Agents choisis, par tour : la clé est le nombre de messages de l'utilisateur déjà dans le fil. */
export type AgentsParTour = Record<number, string | null>;

/**
 * Agent du prochain message : le choix local (`undefined` tant que rien n'est choisi, `null` pour
 * l'analyste), sinon celui de l'état du fil. `connus` : noms de la liste lue, `null` avant sa
 * lecture, où rien n'est conclu. `disparu` : l'agent voulu n'existe plus, l'analyste prend la suite.
 */
export function agentDuFil(
  choix: string | null | undefined,
  etat: string | null | undefined,
  connus: readonly string[] | null,
): { agent: string | null; disparu: string | null } {
  const voulu = (choix === undefined ? etat : choix) ?? null;
  if (voulu === null || connus === null || connus.includes(voulu)) {
    return { agent: voulu, disparu: null };
  }
  return { agent: null, disparu: voulu };
}

/**
 * Nom de l'agent qui a répondu. `tour` : rang (à partir de 0) du message de l'utilisateur
 * auquel la réponse répond. Un tour sans choix enregistré (fil rouvert) prend l'agent de l'état
 * pour le dernier tour seulement, rien pour les autres.
 */
export function agentDeReponse(
  tour: number,
  nombreTours: number,
  choisis: AgentsParTour,
  courant: string | null | undefined,
): string | null {
  if (tour < 0) return null;
  const choisi = choisis[tour];
  if (choisi !== undefined) return choisi;
  return tour === nombreTours - 1 ? (courant ?? null) : null;
}

/**
 * L'agent du tour `tour` diffère de celui du tour précédent (spec 23) : le modèle ou les outils
 * changent, le cache du fil repart de zéro. Faux si l'un des deux choix n'est pas enregistré
 * (fil rouvert) : on ne devine pas.
 */
export function agentChange(tour: number, choisis: AgentsParTour): boolean {
  if (tour < 1) return false;
  const avant = choisis[tour - 1];
  const maintenant = choisis[tour];
  return avant !== undefined && maintenant !== undefined && avant !== maintenant;
}
