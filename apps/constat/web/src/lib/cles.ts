// Clés de modèle manquantes : fonctions pures (spec 20, « sans clé de modèle »).
import { AGENT_URL } from "@/lib/agent";
import { ErreurProjet, type CleHarnais } from "@/lib/projets";

/** Noms des clés que le modèle de la conversation, d'un assistant ou d'un agent peut exiger. */
export const CLES_MODELE = ["OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY"];

/** Ce que la route des clés rend : la présence, la source et la fin, jamais la valeur. */
export interface EtatCle {
  presente: boolean;
  source: "trousseau" | "environnement" | null;
  fin: string | null;
}

const INJOIGNABLE =
  "Le serveur de l'agent ne répond pas. Vérifie qu'il tourne sur " + AGENT_URL + ".";

/**
 * Route à part, jamais un run (décision 0018) : la valeur ne doit passer ni par un point de
 * reprise ni par une trace. Les messages d'erreur ne citent jamais la requête.
 */
async function appelerRoute(nom: string, init: RequestInit): Promise<EtatCle> {
  let reponse: Response;
  try {
    reponse = await fetch(`${AGENT_URL}/constat/cles/${nom}`, init);
  } catch {
    throw new ErreurProjet(INJOIGNABLE, true);
  }
  const corps: unknown = await reponse.json().catch(() => null);
  const lu = (corps ?? {}) as Partial<EtatCle> & { erreur?: unknown };
  if (!reponse.ok) {
    throw new ErreurProjet(
      typeof lu.erreur === "string" && lu.erreur ? lu.erreur : "Réponse inattendue du serveur.",
    );
  }
  return { presente: Boolean(lu.presente), source: lu.source ?? null, fin: lu.fin ?? null };
}

/** Enregistre une clé dans le trousseau (`PUT`, valeur dans le corps). */
export function enregistrerCle(nom: string, valeur: string): Promise<EtatCle> {
  return appelerRoute(nom, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ valeur }),
  });
}

/** Retire une clé du trousseau (`DELETE`). */
export function retirerCle(nom: string): Promise<EtatCle> {
  return appelerRoute(nom, { method: "DELETE" });
}

/** Clés de modèle absentes (la présence seulement, jamais la valeur). */
export function clesModeleManquantes(cles: CleHarnais[]): string[] {
  return cles.filter((c) => CLES_MODELE.includes(c.nom) && !c.presente).map((c) => c.nom);
}

/** Message d'une exécution de modèle qui échoue : nomme la clé manquante quand on la voit. */
export function messageEchecAssistant(cles: CleHarnais[], erreur: unknown): string {
  const manquantes = clesModeleManquantes(cles);
  if (manquantes.length > 0) {
    const noms = manquantes.join(" ou ");
    return `Clé de modèle absente : ${noms}. Ajoute-la dans Paramètres, Fournisseurs, puis réessaie.`;
  }
  const detail = erreur instanceof Error && erreur.message ? ` (${erreur.message})` : "";
  return `Le modèle n'a pas répondu${detail}. Les clés de modèle sont posées : vérifie les journaux de l'agent.`;
}
