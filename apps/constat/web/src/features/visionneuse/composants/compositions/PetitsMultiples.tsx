import {
  SEUIL_COMPACT,
  decimalesDe,
  formaterNombre,
  formaterValeur,
  libelleCategorie,
  uniteDe,
} from "../../format";
import { CARACTERE_GRADUATION, couleurSerie, tronquer } from "../../graphiques";
import type { DonneesPetitsMultiples, Encodage } from "../../types";

/** Titres, bornes et périodes en `slide-axis` (16 px). */
const ECART = 24;
const HAUTEUR_TITRE = 28;
const HAUTEUR_AXE = 24;
const LARGEUR_AXE = 56;

function colonnes(n: number): number {
  if (n <= 3) return n;
  return n <= 4 ? 2 : n <= 6 ? 3 : 4;
}

/** Tracé d'une série : `M` au premier point, `L` ensuite, une valeur absente interrompt la ligne. */
function trace(valeurs: (number | null)[], x: (i: number) => number, y: (v: number) => number) {
  let precedent = false;
  const morceaux: string[] = [];
  valeurs.forEach((v, i) => {
    if (v === null) {
      precedent = false;
      return;
    }
    morceaux.push(`${precedent ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`);
    precedent = true;
  });
  return morceaux.join(" ");
}

/**
 * `petits_multiples` (spec 77) : un petit graphique par modalité, tous à la même échelle
 * (`min` et `max` calculés par Python) pour que la hauteur d'une courbe se compare d'un panneau à
 * l'autre. Les bornes de l'échelle sont écrites sur le premier panneau de chaque rangée.
 */
export function PetitsMultiples({
  donnees,
  encodage,
  largeur,
  hauteur,
}: {
  donnees: DonneesPetitsMultiples;
  encodage: Encodage;
  largeur: number;
  hauteur: number;
}) {
  const unite = uniteDe(encodage, 0);
  const n = donnees.panneaux.length;
  const nombreColonnes = Math.max(1, colonnes(n));
  const nombreLignes = Math.ceil(n / nombreColonnes);
  const largeurPanneau = (largeur - ECART * (nombreColonnes - 1)) / nombreColonnes;
  const hauteurPanneau = (hauteur - ECART * (nombreLignes - 1)) / nombreLignes;
  const min = donnees.min ?? 0;
  const max = donnees.max ?? 1;
  const hauteurTrace = hauteurPanneau - HAUTEUR_TITRE - HAUTEUR_AXE;
  const largeurTrace = largeurPanneau - LARGEUR_AXE;
  const pas = donnees.categories.length > 1 ? largeurTrace / (donnees.categories.length - 1) : 0;
  const x = (i: number) => LARGEUR_AXE + i * pas;
  const y = (v: number) => HAUTEUR_TITRE + ((max - v) / (max - min || 1)) * hauteurTrace;
  const maxCarTitre = Math.max(4, Math.floor(largeurPanneau / CARACTERE_GRADUATION));
  const premiere = donnees.categories[0] ?? "";
  const derniere = donnees.categories.at(-1) ?? "";

  return (
    <svg width={largeur} height={hauteur} role="img" aria-label={`${n} panneaux à même échelle`}>
      {donnees.panneaux.map((panneau, k) => {
        const colonne = k % nombreColonnes;
        const ligne = Math.floor(k / nombreColonnes);
        const dernier = panneau.valeurs.reduce<number>((r, v, i) => (v === null ? r : i), -1);
        return (
          <g
            key={`${k}-${panneau.nom}`}
            transform={`translate(${colonne * (largeurPanneau + ECART)} ${ligne * (hauteurPanneau + ECART)})`}
          >
            <text x={0} y={16} className="fill-ink text-slide-axis font-semibold">
              <title>{panneau.nom}</title>
              {tronquer(panneau.nom, maxCarTitre)}
            </text>
            <line
              x1={LARGEUR_AXE}
              x2={largeurPanneau}
              y1={y(min)}
              y2={y(min)}
              stroke="var(--color-hairline)"
            />
            <line
              x1={LARGEUR_AXE}
              x2={largeurPanneau}
              y1={y(max)}
              y2={y(max)}
              stroke="var(--color-hairline)"
              strokeDasharray="2 4"
            />
            {colonne === 0 ? (
              <>
                <text
                  x={LARGEUR_AXE - 6}
                  y={y(max)}
                  dy="0.35em"
                  textAnchor="end"
                  className="fill-body text-slide-axis tabular-nums"
                >
                  {formaterNombre(max, { compactDes: 1000 })}
                </text>
                <text
                  x={LARGEUR_AXE - 6}
                  y={y(min)}
                  dy="0.35em"
                  textAnchor="end"
                  className="fill-body text-slide-axis tabular-nums"
                >
                  {formaterNombre(min, { compactDes: 1000 })}
                </text>
              </>
            ) : null}
            <path
              d={trace(panneau.valeurs, x, y)}
              fill="none"
              stroke={couleurSerie(0)}
              strokeWidth={2}
              strokeLinejoin="round"
            />
            {dernier >= 0 ? (
              <circle
                cx={x(dernier)}
                cy={y(panneau.valeurs[dernier] ?? min)}
                r={3.5}
                fill={couleurSerie(0)}
              >
                <title>
                  {formaterValeur(panneau.valeurs[dernier] ?? null, unite, {
                    compactDes: SEUIL_COMPACT,
                    decimales: decimalesDe(encodage, 0),
                  })}
                </title>
              </circle>
            ) : null}
            {ligne === nombreLignes - 1 || k + nombreColonnes >= n ? (
              <>
                <text x={LARGEUR_AXE} y={hauteurPanneau - 4} className="fill-body text-slide-axis">
                  {libelleCategorie(premiere)}
                </text>
                <text
                  x={largeurPanneau}
                  y={hauteurPanneau - 4}
                  textAnchor="end"
                  className="fill-body text-slide-axis"
                >
                  {libelleCategorie(derniere)}
                </text>
              </>
            ) : null}
          </g>
        );
      })}
    </svg>
  );
}
