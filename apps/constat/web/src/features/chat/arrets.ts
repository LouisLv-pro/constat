// Tours arrêtés par l'utilisateur. Le SDK retire la réponse en cours, et l'agent ne l'enregistre pas
// (un nœud annulé n'écrit rien) : le texte lu est gardé ici, par fil, jusqu'au rechargement.
import { AIMessage, HumanMessage, type BaseMessage } from "@langchain/core/messages";
import { texteBrutMessage } from "./chiffres";
import { estReponseFinale } from "./envois";

export interface Arret {
  /** Le dernier message affiché au moment de l'arrêt. */
  id: string | undefined;
  /** Si c'est une réponse, celui d'avant : elle peut quitter le fil, sa place reste. */
  apres: string | undefined;
  texte: string;
}

const parFil = new Map<string, Arret[]>();

export function arretsDuFil(fil: string | null): Arret[] {
  return (fil !== null && parFil.get(fil)) || [];
}

export function garderArrets(fil: string, arrets: Arret[]): void {
  parFil.set(fil, arrets);
}

export function arretDe(messages: readonly BaseMessage[]): Arret | null {
  const dernier = messages.at(-1);
  if (!dernier) return null;
  return {
    id: dernier.id,
    apres: HumanMessage.isInstance(dernier) ? undefined : messages.at(-2)?.id,
    texte: AIMessage.isInstance(dernier) ? texteBrutMessage(dernier) : "",
  };
}

/**
 * Les arrêts à montrer sous un message. Rien sous une réponse finale restée dans le fil : le tour a
 * fini avant l'arrêt.
 */
export function arretsSous(
  message: BaseMessage,
  messages: readonly BaseMessage[],
  arrets: readonly Arret[],
): Arret[] {
  return arrets.filter(({ id, apres }) =>
    id === message.id
      ? !estReponseFinale(message)
      : apres !== undefined && apres === message.id && !messages.some((m) => m.id === id),
  );
}

/** Une relance remplace la cible et tout ce qui la suit : leurs arrêts partent avec. */
export function sansArretsDepuis(
  arrets: readonly Arret[],
  messages: readonly BaseMessage[],
  cible: string,
): Arret[] {
  const rang = messages.findIndex((m) => m.id === cible);
  const remplaces = new Set(rang < 0 ? [] : messages.slice(rang).map((m) => m.id));
  return arrets.filter(
    ({ id, apres }) => !remplaces.has(id) && (apres === undefined || !remplaces.has(apres)),
  );
}
