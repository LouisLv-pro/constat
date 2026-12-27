// Spec 72 : essai d'un fournisseur avant de l'enregistrer (route à part, décision 0021).
import { AGENT_URL } from "@/lib/agent";
import { ErreurProjet } from "@/lib/projets";

/** Ce que rend l'essai : le nombre de modèles, ou une erreur classée et sa phrase fixe. */
export type ReponseEssai = { modeles: number } | { erreur: string; message: string };

const INJOIGNABLE =
  "Le serveur de l'agent ne répond pas. Vérifie qu'il tourne sur " + AGENT_URL + ".";

/**
 * `POST /constat/fournisseurs/essai`, même transport que la route des clés : la valeur part dans
 * le corps, jamais dans l'adresse ni par un run. Rien n'est gardé côté serveur. Un refus (403,
 * 422) lève une `ErreurProjet` au message du champ `erreur`.
 */
export async function essayerFournisseur(corps: Record<string, unknown>): Promise<ReponseEssai> {
  let reponse: Response;
  try {
    reponse = await fetch(`${AGENT_URL}/constat/fournisseurs/essai`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(corps),
    });
  } catch {
    throw new ErreurProjet(INJOIGNABLE, true);
  }
  const lu = ((await reponse.json().catch(() => null)) ?? {}) as {
    modeles?: unknown;
    erreur?: unknown;
    message?: unknown;
  };
  if (!reponse.ok) {
    throw new ErreurProjet(
      typeof lu.erreur === "string" && lu.erreur ? lu.erreur : "Réponse inattendue du serveur.",
    );
  }
  if (typeof lu.modeles === "number") return { modeles: lu.modeles };
  if (typeof lu.erreur === "string") {
    return { erreur: lu.erreur, message: typeof lu.message === "string" ? lu.message : "" };
  }
  throw new ErreurProjet("Réponse inattendue du serveur.");
}
