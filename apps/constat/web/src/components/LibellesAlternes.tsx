import type { ReactNode } from "react";
import { classes } from "@/lib/ui";

interface Etat {
  icone?: ReactNode;
  libelle: string;
}

/**
 * Spec 67 : contenu d'un bouton qui change de libellé (« Copier » puis « Copié »). Tous les états
 * restent dans la même cellule d'une grille : le bouton garde la largeur du plus long. Le libellé
 * caché est transparent et retiré de l'arbre d'accessibilité ; l'échange se fait en 150 ms avec
 * 2 px de flou.
 */
export function LibellesAlternes({ etats, actif }: { etats: Etat[]; actif: number }) {
  return (
    <span className="inline-grid">
      {etats.map((etat, i) => (
        <span
          key={etat.libelle}
          aria-hidden={i === actif ? undefined : true}
          className={classes(
            "col-start-1 row-start-1 inline-flex items-center justify-center gap-1 transition-[opacity,filter] duration-150 ease-out motion-reduce:transition-none",
            i === actif ? "opacity-100" : "opacity-0 blur-[2px]",
          )}
        >
          {etat.icone}
          {etat.libelle}
        </span>
      ))}
    </span>
  );
}
