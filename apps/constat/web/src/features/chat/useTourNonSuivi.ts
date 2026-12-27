import { useEffect, useRef, useState } from "react";
import { lireTourDuFil } from "@/lib/conversations";
import { useDernier } from "@/lib/useDernier";

const DELAI_MS = 400;
const DELAI_MAX_MS = 5000;
/** Environ cinq minutes, comme `useFilEnAttente`. */
const LECTURES_MAX = 65;
/** Un flux qui se dit au repos malgré plusieurs rattachements ne suivra pas ce tour. */
const REPRISES_MAX = 3;

/**
 * Spec 107 : un fil rouvert avec ses messages, dont un nouveau tour n'a pas encore commencé. Son dernier
 * point de reprise est celui du tour d'avant : le SDK le croit fini et ne le relit plus. Tant que le
 * serveur le dit occupé, on attend ; dès que le tour a commencé ou fini, `reprendre` rattache le fil.
 * Un fil sans message relève de `useFilEnAttente`.
 *
 * `auRepos` : le fil est lu, a des messages, et rien n'y est suivi ni envoyé d'ici. Rend vrai pendant
 * l'attente.
 */
export function useTourNonSuivi({
  fil,
  auRepos,
  reprendre,
}: {
  fil: string | null;
  auRepos: boolean;
  reprendre: () => void;
}): boolean {
  const [attend, setAttend] = useState(false);
  const reprises = useRef(0);
  const lireReprendre = useDernier(reprendre);
  useEffect(() => {
    if (fil === null || !auRepos || reprises.current >= REPRISES_MAX) return;
    let annule = false;
    let minuteur: number | undefined;
    let attendu = false;
    let lectures = 0;
    const lire = async (delai: number) => {
      lectures += 1;
      // Une lecture en échec ne dit rien : on continue une attente commencée, on n'en commence pas.
      const lu = await lireTourDuFil(fil).catch(() =>
        attendu ? ("attente" as const) : ("repos" as const),
      );
      if (annule) return;
      if (lu === "attente" && lectures < LECTURES_MAX) {
        attendu = true;
        setAttend(true);
        minuteur = window.setTimeout(() => void lire(Math.min(delai * 1.5, DELAI_MAX_MS)), delai);
        return;
      }
      setAttend(false);
      if (lu !== "commence" && !attendu) return;
      reprises.current += 1;
      lireReprendre()();
    };
    void lire(DELAI_MS);
    return () => {
      annule = true;
      window.clearTimeout(minuteur);
    };
  }, [fil, auRepos, lireReprendre]);
  return attend && auRepos;
}
