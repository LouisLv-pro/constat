import { useEffect, useState } from "react";

/** `echec` : l'état du fil n'a pas pu être lu ; son modèle, son niveau et son agent sont inconnus. */
export type LectureFil = "en-cours" | "lu" | "echec";

/**
 * Où en est la lecture de l'état du fil. `promesse` : celle du SDK (`hydrationPromise`), neuve à
 * chaque fil attaché. Ni les messages affichés ni l'erreur du flux ne le disent : le flux peut
 * rendre des messages après une lecture en échec. `recu` : un message envoyé est arrivé, le serveur
 * a rendu l'état entier avec lui.
 */
export function useLectureFil(promesse: Promise<void> | undefined, recu: boolean): LectureFil {
  const [fin, setFin] = useState<{ de: Promise<void>; etat: "lu" | "echec" } | null>(null);
  useEffect(() => {
    if (!promesse) return;
    let annule = false;
    const finir = (etat: "lu" | "echec") => {
      if (annule) return;
      setFin((f) => (f?.de === promesse && f.etat === "lu" ? f : { de: promesse, etat }));
    };
    promesse.then(
      () => finir("lu"),
      () => finir("echec"),
    );
    return () => {
      annule = true;
    };
  }, [promesse]);
  const etat = fin !== null && fin.de === promesse ? fin.etat : "en-cours";
  if (recu && promesse && etat !== "lu") setFin({ de: promesse, etat: "lu" });
  return etat;
}
