// Spec 108 : région du compte LangSmith et vérification de la clé (routes à part, décision 0035).
import { AGENT_URL } from "@/lib/agent";
import { ErreurProjet, type EtatLangsmith } from "@/lib/projets";

const INJOIGNABLE =
  "Le serveur de l'agent ne répond pas. Vérifie qu'il tourne sur " + AGENT_URL + ".";

async function appelerRoute(route: string, init: RequestInit): Promise<EtatLangsmith> {
  let reponse: Response;
  try {
    reponse = await fetch(`${AGENT_URL}/constat/langsmith/${route}`, init);
  } catch {
    throw new ErreurProjet(INJOIGNABLE, true);
  }
  const lu = ((await reponse.json().catch(() => null)) ?? {}) as EtatLangsmith & {
    erreur?: unknown;
  };
  if (!reponse.ok || !Array.isArray(lu.regions)) {
    throw new ErreurProjet(
      typeof lu.erreur === "string" && lu.erreur ? lu.erreur : "Réponse inattendue du serveur.",
    );
  }
  return lu;
}

/** Garde la région du compte ; les traces suivantes y partent, sans redémarrer. */
export function definirRegionLangsmith(region: string): Promise<EtatLangsmith> {
  return appelerRoute("region", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ region }),
  });
}

/** Demande à LangSmith s'il accepte la clé en usage, sans lui envoyer de donnée. */
export function verifierLangsmith(): Promise<EtatLangsmith> {
  return appelerRoute("essai", { method: "POST" });
}
