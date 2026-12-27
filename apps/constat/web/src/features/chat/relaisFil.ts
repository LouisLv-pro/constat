// Spec 54 : l'état du fil quitté, tel que l'action `preparer_relais` le lit. Le serveur lit des
// messages « objet ou dict » ; on n'envoie que le nécessaire : les demandes de l'utilisateur, les
// appels d'outils (pour les notes retenues) et l'état des résultats. Jamais le texte de
// l'assistant ni un résultat d'outil (le relais n'en porte aucun).
import { AIMessage, HumanMessage, ToolMessage, type BaseMessage } from "@langchain/core/messages";
import type { AgentState } from "./types";

type MessageRelais =
  | { type: "human"; content: string }
  | {
      type: "ai";
      content: "";
      tool_calls: { id?: string; name: string; args: Record<string, unknown> }[];
    }
  | { type: "tool"; content: ""; tool_call_id: string; status: string };

export function messagesPourRelais(messages: readonly BaseMessage[]): MessageRelais[] {
  const sortie: MessageRelais[] = [];
  for (const message of messages) {
    if (HumanMessage.isInstance(message)) {
      sortie.push({ type: "human", content: message.text });
    } else if (AIMessage.isInstance(message)) {
      const appels = (message.tool_calls ?? []).filter((a) => a.name === "memoriser");
      if (appels.length > 0) {
        sortie.push({
          type: "ai",
          content: "",
          tool_calls: appels.map((a) => ({ id: a.id, name: a.name, args: a.args })),
        });
      }
    } else if (ToolMessage.isInstance(message)) {
      sortie.push({
        type: "tool",
        content: "",
        tool_call_id: message.tool_call_id,
        status: message.status ?? "success",
      });
    }
  }
  return sortie;
}

/** `fil` de l'action : messages, analyses, supports et titre du fil quitté. */
export function filPourRelais({
  messages,
  valeurs,
  titre,
}: {
  messages: readonly BaseMessage[];
  valeurs: Partial<AgentState> | undefined;
  titre: string;
}): Record<string, unknown> {
  // Spec 92 : pour écarter une note annulée depuis. Ni `avant` ni `apres` : seulement de quoi la
  // reconnaître.
  const suivis = Object.entries(valeurs?.enregistrements ?? {}).map(
    ([appel, { objet, nature, carte, etat, cle, empreinte, libelle }]) => [
      appel,
      { objet, nature, carte, etat, cle, empreinte, libelle },
    ],
  );
  return {
    messages: messagesPourRelais(messages),
    analyses_du_fil: valeurs?.analyses_du_fil ?? [],
    artefacts: valeurs?.artefacts ?? [],
    titre,
    ...(suivis.length > 0 ? { enregistrements: Object.fromEntries(suivis) } : {}),
  };
}
