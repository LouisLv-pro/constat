import { cn } from "../../classes";
import { colonnesNumeriques, formaterNombre } from "../../format";
import { TABLEAU, coupeTableau } from "../../miseEnPage";
import type { DonneesTableau } from "../../types";

/**
 * `tableau` : les lignes qui tiennent dans la zone, cellules coupées (entières au survol), et une
 * note qui dit combien de lignes ne sont pas affichées.
 */
export function Tableau({ donnees, hauteur }: { donnees: DonneesTableau; hauteur: number }) {
  const { visibles, nonAffichees } = coupeTableau(
    donnees.lignes.length,
    donnees.restantes,
    hauteur,
  );
  const numeriques = colonnesNumeriques(donnees.colonnes.length, donnees.lignes);
  return (
    <div className="flex h-full flex-col">
      <table className="w-full table-fixed border-collapse text-slide-axis">
        <thead>
          <tr className="border-b border-hairline" style={{ height: TABLEAU.entete }}>
            {donnees.colonnes.map((colonne, c) => (
              <th
                key={`${c}-${colonne}`}
                scope="col"
                title={colonne}
                className={cn(
                  "px-3 pb-2 align-bottom font-medium text-body first:pl-0 last:pr-0",
                  numeriques[c] ? "text-right" : "text-left",
                )}
              >
                <span className="line-clamp-2 break-words">{colonne}</span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {donnees.lignes.slice(0, visibles).map((ligne, l) => (
            <tr key={l} className="h-9 border-b border-hairline">
              {donnees.colonnes.map((_, c) => {
                const cellule = ligne[c] ?? "";
                return (
                  <td
                    key={c}
                    title={cellule}
                    className={cn(
                      "truncate px-3 text-ink first:pl-0 last:pr-0",
                      numeriques[c] ? "text-right tabular-nums" : "text-left",
                    )}
                  >
                    {cellule}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {nonAffichees > 0 ? (
        <p className="flex h-8 items-end text-slide-footer text-body">
          {nonAffichees === 1 ? "1 autre ligne" : `${formaterNombre(nonAffichees)} autres lignes`}{" "}
          dans l'analyse
        </p>
      ) : null}
    </div>
  );
}
