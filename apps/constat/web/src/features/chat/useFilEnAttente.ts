import { useEffect, useRef } from "react";
import { lireFilSansMessage } from "@/lib/conversations";

const DELAI_MS = 500;
const DELAI_MAX_MS = 5000;
/** Environ cinq minutes : au-delà, le fil se montre tel quel. */
const LECTURES_MAX = 65;

/** `attente` : le fil est détaché, son tour attend le sien. `reprise` : rattaché, le flux le relit. */
export type EtatAttente = "non" | "attente" | "reprise";

/**
 * Un fil rouvert avant que son tour commence n'a aucun point de reprise. Le SDK le croit fini et ne
 * suit pas son flux. Tant que le serveur le dit occupé, son état est relu, de moins en moins souvent
 * et un nombre borné de fois ; dès qu'il a des messages, l'abonnement normal reprend.
 */
export function useFilEnAttente({
  fil,
  vide,
  etat,
  definir,
}: {
  /** Le fil ouvert au montage ; `null` pour une conversation neuve. */
  fil: string | null;
  /** Le fil est lu, sans message ni tour suivi. */
  vide: boolean;
  etat: EtatAttente;
  definir: (etat: EtatAttente) => void;
}) {
  const lectures = useRef(0);
  useEffect(() => {
    if (fil === null || !vide) return;
    if (etat === "non" && lectures.current >= LECTURES_MAX) return;
    let minuteur: number | undefined;
    let annule = false;
    const lire = async (delai: number) => {
      lectures.current += 1;
      // Une lecture en échec ne dit rien du tour : on relit, dans la même limite.
      const lu = await lireFilSansMessage(fil).catch(() => "attente" as const);
      if (annule) return;
      // Rattacher le fil ne le relit que s'il a été détaché : jamais les deux dans le même rendu.
      if (etat === "non") {
        if (lu !== "vide") definir("attente");
      } else if (lu === "lisible") definir("reprise");
      else if (lu === "vide" || lectures.current >= LECTURES_MAX) definir("non");
      else {
        minuteur = window.setTimeout(() => void lire(Math.min(delai * 1.5, DELAI_MAX_MS)), delai);
      }
    };
    // Rattaché et toujours vide : on reprend au début, dans la même limite.
    if (etat === "reprise") minuteur = window.setTimeout(() => definir("non"), DELAI_MS);
    else void lire(DELAI_MS);
    return () => {
      annule = true;
      window.clearTimeout(minuteur);
    };
  }, [fil, vide, etat, definir]);
}
