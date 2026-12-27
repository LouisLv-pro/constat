import { useEffect, useState } from "react";
import { compterConversations } from "@/lib/conversations";

/** Comptes lancés en même temps, au plus. */
export const COMPTES_PARALLELES = 4;

/**
 * Spec 69 : nombre de conversations non archivées de chaque projet, compté par l'interface (les
 * fils sont sur le serveur LangGraph, hors du graphe `projet`). Recompté quand la liste des
 * projets change, ou quand `version` change (conversation créée, supprimée, archivée ou
 * désarchivée). Par lots de `COMPTES_PARALLELES`. Un projet dont le compte échoue est absent :
 * sa ligne n'affiche pas de nombre.
 */
export function useNbConversations(ids: readonly string[], version: number) {
  const [comptes, setComptes] = useState<Record<string, number>>({});
  const cle = ids.join("\n");

  useEffect(() => {
    let annule = false;
    const projets = cle === "" ? [] : cle.split("\n");
    void (async () => {
      const suivants: Record<string, number> = {};
      for (let debut = 0; debut < projets.length; debut += COMPTES_PARALLELES) {
        const lot = projets.slice(debut, debut + COMPTES_PARALLELES);
        const resultats = await Promise.all(
          lot.map(async (id) => [id, await compterConversations(id)] as const),
        );
        if (annule) return;
        for (const [id, nombre] of resultats) if (nombre !== null) suivants[id] = nombre;
      }
      if (!annule) setComptes(suivants);
    })();
    return () => {
      annule = true;
    };
  }, [cle, version]);

  return comptes;
}
