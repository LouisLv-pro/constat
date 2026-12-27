import { cn } from "../../classes";
import { formaterNombre, optionsFormat } from "../../format";
import type { Encodage, Tuile } from "../../types";
import { TexteCoupe } from "../rendu";

const COLONNES = {
  1: "grid-cols-1",
  2: "grid-cols-2",
  3: "grid-cols-3",
  4: "grid-cols-4",
} as const;

/** Spec 87 : notation compacte si et seulement si Python a posé `format: "compact"`. */
function nombreEtUnite(valeur: number | null, unite: string | null, format: Tuile["format"]) {
  const nombre = formaterNombre(valeur, optionsFormat(format));
  return { nombre, unite: valeur === null ? null : unite };
}

/** `chiffre_cle` : un seul nombre, très grand, son libellé dessous. */
export function ChiffreCle({ tuile, encodage }: { tuile: Tuile; encodage: Encodage }) {
  const colonne = encodage.valeurs[0];
  const { nombre, unite } = nombreEtUnite(
    tuile.valeur,
    colonne ? (encodage.unites[colonne] ?? null) : null,
    tuile.format,
  );
  return (
    <div className="flex h-full flex-col justify-center gap-4">
      <p className="flex items-baseline gap-3 font-heading text-ink tabular-nums">
        <span className="text-figure-xl">{nombre}</span>
        {unite ? <span className="text-display-lg text-body">{unite}</span> : null}
      </p>
      {tuile.libelle ? (
        <TexteCoupe
          texte={tuile.libelle}
          lignes={2}
          className="max-w-xl text-slide-body text-body"
        />
      ) : null}
    </div>
  );
}

/**
 * `rangee_kpi` : 2 à 4 nombres côte à côte, séparés par un filet. La tuile i porte l'unité de
 * `encodage.valeurs[i]`.
 */
export function RangeeKpi({ tuiles, encodage }: { tuiles: Tuile[]; encodage: Encodage }) {
  return (
    <div className="flex h-full items-center">
      <ul
        className={cn(
          "grid w-full",
          COLONNES[Math.min(4, Math.max(1, tuiles.length)) as 1 | 2 | 3 | 4],
        )}
      >
        {tuiles.map((tuile, i) => {
          const colonne = encodage.valeurs[i];
          const { nombre, unite } = nombreEtUnite(
            tuile.valeur,
            colonne ? (encodage.unites[colonne] ?? null) : null,
            tuile.format,
          );
          return (
            <li
              key={`${i}-${tuile.libelle ?? ""}`}
              className={cn(
                "flex min-w-0 flex-col gap-3 px-8",
                i === 0 ? "pl-0" : "border-l border-hairline",
              )}
            >
              <p className="flex items-baseline gap-2 font-heading text-ink tabular-nums">
                <span className="text-figure-lg">{nombre}</span>
                {unite ? <span className="text-display-sm text-body">{unite}</span> : null}
              </p>
              {tuile.libelle ? (
                <TexteCoupe
                  texte={tuile.libelle}
                  lignes={2}
                  className="text-slide-axis text-body"
                />
              ) : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
