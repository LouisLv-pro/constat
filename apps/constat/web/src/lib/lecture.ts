import { AGENT_URL } from "@/lib/agent";

// Spec 96, décision 0030 : mêmes actions que `graphe_projet.LECTURES`. L'agent fait foi : une
// action en trop ici est refusée par la route et repasse par la file ; une action oubliée y reste.
const LECTURES = new Set([
  "lister",
  "ouvrir",
  "reglages",
  "lister_modeles",
  "lister_fournisseurs",
  "lister_connexions",
  "catalogue_fournisseur",
  "lister_skills",
  "lire_skill",
  "lister_agents",
  "lire_usage",
  "lire_journal",
  "lire_contexte",
  "lire_decisions_jev",
  "lire_document",
  "apercu_source",
  "lire_depots",
  "proposer_tests",
  "diagnostiquer",
  "suggerer",
  "lire_support",
  "lire_affichage",
  "lire_textes",
  "lire_preuves",
  "comparer_versions",
  "exporter_methode",
  "prevoir_depot",
  "texte_diagnostic",
  "lire_tableau_de_bord",
  "versions_tableau_de_bord",
  "lire_trames",
]);

// Spec 104, décision 0034 : mêmes actions que `graphe_projet.GESTES`.
const GESTES = new Set([
  "renommer_projet",
  "definir_etat_projet",
  "etat_support",
  "etat_source",
  "donner_avis",
  "forme_affichage",
  "etat_tableau_de_bord",
]);

export function estLecture(demande: unknown): boolean {
  if (typeof demande !== "object" || demande === null) return false;
  const { action, actualiser } = demande as { action?: unknown; actualiser?: unknown };
  return typeof action === "string" && LECTURES.has(action) && actualiser !== true;
}

const ECRITURES_DE_TABLEAU = new Set([
  "grille_tableau_de_bord",
  "retablir_tableau_de_bord",
  "supprimer_tableau_de_bord",
]);

/**
 * Spec 112 : une écriture que les lectures n'attendent pas. Un tour de l'agent peut la retenir des
 * minutes, et les filtres du tableau doivent marcher pendant ce temps. Sans risque : le panneau et la
 * barre relisent après elle, et aucun écran n'enregistre une liste où elle manquerait.
 */
export function neRetientPasLesLectures(demande: unknown): boolean {
  const action = (demande as { action?: unknown } | null | undefined)?.action;
  return typeof action === "string" && ECRITURES_DE_TABLEAU.has(action);
}

/** Spec 112 : le tableau de bord que cette demande fait calculer, `null` pour toute autre demande. */
export function tableauLu(demande: unknown): string | null {
  const { action, projet, tableau } = (demande ?? {}) as Record<string, unknown>;
  return action === "lire_tableau_de_bord" ? JSON.stringify([projet, tableau]) : null;
}

/** Archiver une source change ce que l'agent peut interroger : par la file, après son tour. */
export function estGeste(demande: unknown): boolean {
  if (typeof demande !== "object" || demande === null) return false;
  const { action, archive } = demande as { action?: unknown; archive?: unknown };
  if (typeof action !== "string" || !GESTES.has(action)) return false;
  return action !== "etat_source" || archive === undefined;
}

/** La réponse du graphe `projet`, ou `null` si la route est absente ou refuse. */
async function demander(route: string, demande: unknown): Promise<unknown> {
  const reponse = await fetch(`${AGENT_URL}/constat/projet/${route}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(demande),
  });
  if (!reponse.ok) return null;
  const sortie = (await reponse.json()) as { ok?: unknown } | null;
  return typeof sortie?.ok === "boolean" ? sortie : null;
}

/**
 * La réponse du graphe `projet` à une lecture, sans attendre la file des runs. `null` : la
 * demande doit repasser par la file (route absente, refusée ou injoignable).
 */
export function lireHorsDeLaFile(demande: unknown): Promise<unknown> {
  return demander("lecture", demande).catch(() => null);
}

/**
 * Écrit un geste sans attendre la file. `null` : route absente ou refusée, rien n'est écrit, la
 * demande repasse par la file. Un échec du réseau est levé : le geste a pu être écrit, il ne se
 * rejoue pas.
 */
export function ecrireHorsDeLaFile(demande: unknown): Promise<unknown> {
  return demander("geste", demande);
}
