// Spec 09, « Budget du fil atteint » et rappel du dernier message : fonctions pures.
import { HumanMessage, type BaseMessage } from "@langchain/core/messages";
import { coutConnu } from "./compaction";
import type { UsageFil } from "./coutFil";

/** Dernier message de l'utilisateur du fil, ou `null`. */
export function dernierEnvoye(messages: readonly BaseMessage[]): HumanMessage | null {
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (message && HumanMessage.isInstance(message)) return message;
  }
  return null;
}

/** Son texte. Sert au rappel et à « Réessayer ». */
export function derniereQuestion(messages: readonly BaseMessage[]): string | null {
  return dernierEnvoye(messages)?.text ?? null;
}

/**
 * Vrai quand le budget du fil est atteint ; faux sans budget connu (fil plus ancien).
 * Spec 54 : quand le coût du fil est connu (origine `rapporte` ou `estime`), le serveur arrête
 * le fil sur le budget en coût et ignore celui des tokens ; sans prix, les tokens comptent.
 * Le budget en coût n'est pas dans l'état du fil : il vient de `lister_modeles`. Tant qu'il est
 * `undefined` (pas encore lu) avec un coût connu, on ne conclut pas.
 */
export function budgetAtteint({
  tokens,
  budget,
  usage,
  budgetCout,
}: {
  tokens?: number;
  budget?: number;
  usage?: {
    cout?: number | null;
    origine?: UsageFil["origine"];
    tokens_sans_prix?: number;
  };
  budgetCout?: number | null;
}): boolean {
  if (coutConnu(usage)) {
    if (budgetCout === undefined) return false;
    if (budgetCout !== null && budgetCout > 0) {
      // Fil mêlé : les tokens des appels sans prix ne bougent pas le coût, mais le serveur
      // s'arrête quand ils atteignent le budget en tokens.
      const sansPrix = (usage as { tokens_sans_prix?: number }).tokens_sans_prix ?? 0;
      return usage.cout >= budgetCout || Boolean(budget && budget > 0 && sansPrix >= budget);
    }
  }
  return Boolean(budget && budget > 0 && (tokens ?? 0) >= budget);
}
