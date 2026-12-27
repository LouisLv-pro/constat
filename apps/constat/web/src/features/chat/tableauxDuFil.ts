// Spec 112 : quel tableau de bord du fil s'ouvre. Fonction pure.

interface MessageLu {
  tool_calls?: readonly { id?: string; name: string }[];
  /** Message d'outil seulement. */
  tool_call_id?: string;
  status?: string;
}

/**
 * L'appel dont le tableau s'ouvre parmi ceux que le fil vient de montrer : le dernier. `null` si un
 * support, nouveau lui aussi, a été composé après lui : à la réouverture d'un fil, tout arrive d'un
 * coup, et un seul des deux tient à droite.
 */
export function tableauAOuvrir(
  messages: readonly object[],
  nouveaux: ReadonlySet<string>,
  supportNouveau: boolean,
): string | null {
  const refuses = new Set<string | undefined>();
  for (const message of [...messages].reverse() as MessageLu[]) {
    if (message.status === "error") refuses.add(message.tool_call_id);
    for (const { id, name } of [...(message.tool_calls ?? [])].reverse()) {
      if (id !== undefined && nouveaux.has(id)) return id;
      if (supportNouveau && name === "composer_support" && !refuses.has(id)) return null;
    }
  }
  // Appel introuvable dans le fil : l'état les range dans l'ordre.
  return [...nouveaux].at(-1) ?? null;
}
