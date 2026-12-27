// Ce que porte un envoi, et ce qu'il devient tant que l'agent ne l'a pas reçu. Fonctions pures.
import { AIMessage, HumanMessage, type BaseMessage } from "@langchain/core/messages";
import type { PointReprise } from "@/lib/conversations";
import { texteBrutMessage } from "./chiffres";
import { planReessayer } from "./editionMessage";
import { creerMessage, lirePieces } from "./pieces";

export interface Envoi {
  messages: HumanMessage[];
  /** Point de reprise d'où repart le fil ; `null` : l'envoi s'ajoute à la suite. */
  point: string | null;
  /** Rang, parmi les messages de l'utilisateur, du dernier message de l'envoi. */
  tour: number;
  /** Ids de ceux qui viennent du fil : ils y restent, même si cet envoi n'arrive jamais. */
  repris?: readonly (string | undefined)[];
}

/** Les ids que le fil n'a pas tant que l'envoi n'est pas arrivé. */
export function idsPerdus(envoi: Envoi | null): (string | undefined)[] {
  const repris = envoi?.repris ?? [];
  return (envoi?.messages ?? []).map((m) => m.id).filter((id) => !repris.includes(id));
}

/** Une réponse entière, sans outil à appeler : le tour est fini. */
export function estReponseFinale(message: BaseMessage | undefined): boolean {
  return (
    AIMessage.isInstance(message) && !message.tool_calls?.length && texteBrutMessage(message) !== ""
  );
}

/**
 * L'envoi de `message`. `nonRecu` : l'envoi précédent, que l'agent n'a jamais reçu ; il repart avec
 * celui-ci, du même point de reprise. `cible` : le message affiché que `message` remplace.
 */
export async function preparerEnvoi({
  message,
  cible,
  nonRecu,
  affiches,
  lirePoint,
}: {
  message: HumanMessage;
  cible?: string;
  nonRecu: Envoi | null;
  affiches: readonly BaseMessage[];
  lirePoint: (cible: string, rang: number) => Promise<PointReprise | null>;
}): Promise<Envoi> {
  const humains = affiches.filter((m) => HumanMessage.isInstance(m));
  if (cible === undefined) {
    if (!nonRecu) return { messages: [message], point: null, tour: humains.length };
    return { ...nonRecu, messages: [...nonRecu.messages, message], tour: nonRecu.tour + 1 };
  }
  // Jamais reçu, il n'est dans aucun point : il repart corrigé, à sa place et sous le même id.
  if (nonRecu && idsPerdus(nonRecu).includes(cible)) {
    const corrige = creerMessage(message.text, lirePieces(message), cible);
    return { ...nonRecu, messages: nonRecu.messages.map((m) => (m.id === cible ? corrige : m)) };
  }
  const tour = humains.findIndex((m) => m.id === cible);
  const point = tour < 0 ? null : await lirePoint(cible, humains.length - tour);
  if (!point) throw new Error("Impossible de relancer : ce message est introuvable.");
  // Un point se pose par envoi : un message parti dans la même entrée que la cible n'y est pas.
  const absents = humains.slice(0, tour).filter((m) => !point.ids.includes(m.id ?? ""));
  return {
    messages: [...absents.map((m) => creerMessage(m.text, lirePieces(m), m.id)), message],
    point: point.id,
    tour,
    repris: absents.map((m) => m.id),
  };
}

/**
 * « Réessayer » sous une erreur : renvoyer un envoi, relire le fil, ou rejouer le tour dont la
 * question est déjà dans le fil. Un tour fini n'est jamais rejoué.
 */
export function suiteReessayer({
  nonRecu,
  dernier,
  lectureEnEchec,
  affiches,
}: {
  nonRecu: Envoi | null;
  /** Le dernier envoi de cette page, reçu ou non. */
  dernier: Envoi | null;
  lectureEnEchec: boolean;
  affiches: readonly BaseMessage[];
}): { action: "renvoyer"; envoi: Envoi } | { action: "relire" } | { action: "rejouer" } {
  if (nonRecu) return { action: "renvoyer", envoi: nonRecu };
  if (lectureEnEchec || affiches.length === 0 || estReponseFinale(affiches.at(-1))) {
    return { action: "relire" };
  }
  const plan = planReessayer(
    dernier && dernier.point !== null
      ? { point: dernier.point, tour: dernier.tour, texte: dernier.messages.at(-1)?.text ?? "" }
      : null,
  );
  return plan.rejouer || !dernier ? { action: "rejouer" } : { action: "renvoyer", envoi: dernier };
}
