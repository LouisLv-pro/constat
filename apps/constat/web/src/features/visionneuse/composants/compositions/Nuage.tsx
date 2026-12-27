import { SEUIL_COMPACT, formaterNombre, formaterValeur } from "../../format";
import { couleurSerie, graduations, largeurAxeValeurs } from "../../graphiques";
import type { DonneesNuage, Encodage } from "../../types";

/** Graduations et noms d'axe en `slide-axis` (16 px). */
const MARGE_HAUT = 32;
const MARGE_BAS = 52;
const MARGE_DROITE = 24;
const RAYON = 5;
/** Au-delà, les points ne portent plus leur libellé (il reste à l'infobulle native). */
const MAX_LIBELLES = 12;
/** Trait d'un repère ou de la diagonale : discret, jamais une couleur de série. */
const TRAIT = { stroke: "var(--color-mute)", strokeDasharray: "4 4" } as const;

/**
 * `nuage` (spec 77) : deux mesures l'une contre l'autre, un point par ligne. `x` est la première
 * mesure de l'analyse, `y` la seconde ; les unités peuvent différer. Les axes suivent les
 * données (pas de zéro imposé).
 */
export function Nuage({
  donnees,
  encodage,
  largeur,
  hauteur,
}: {
  donnees: DonneesNuage;
  encodage: Encodage;
  largeur: number;
  hauteur: number;
}) {
  const points = donnees.points.filter(
    (p): p is { libelle: string; x: number; y: number } => p.x !== null && p.y !== null,
  );
  const uniteX = encodage.unites[encodage.valeurs[0] ?? ""] ?? null;
  const uniteY = encodage.unites[encodage.valeurs[1] ?? ""] ?? null;
  // Spec 113 : une diagonale demande les mêmes bornes aux deux axes ; un repère reste dans le cadre.
  const { diagonale, reperes = [] } = donnees;
  const xs = points.map((p) => p.x);
  const ys = [...points.map((p) => p.y), ...reperes.map((r) => r.valeur)];
  const ticksX = graduations(diagonale ? [...xs, ...ys] : xs, 5);
  const ticksY = diagonale ? ticksX : graduations(ys, 5);
  const [x0, x1] = [ticksX[0] ?? 0, ticksX.at(-1) ?? 1];
  const [y0, y1] = [ticksY[0] ?? 0, ticksY.at(-1) ?? 1];
  const gauche = largeurAxeValeurs(ticksY.map((v) => formaterNombre(v, { compactDes: 1000 })));
  const droite = largeur - MARGE_DROITE;
  const haut = MARGE_HAUT;
  const bas = hauteur - MARGE_BAS;
  const x = (v: number) => gauche + ((v - x0) / (x1 - x0 || 1)) * (droite - gauche);
  const y = (v: number) => bas - ((v - y0) / (y1 - y0 || 1)) * (bas - haut);
  const libelles = points.length <= MAX_LIBELLES;
  // Spec 87 : le libellé d'une colonne vient de Python (`encodage.libelles`), jamais de son nom.
  const libelleDe = (colonne: string | undefined) =>
    colonne === undefined ? "" : (encodage.libelles?.[colonne] ?? colonne);
  const nomX = donnees.axes?.x ?? libelleDe(encodage.valeurs[0]);
  const nomY = donnees.axes?.y ?? libelleDe(encodage.valeurs[1]);

  return (
    <svg
      width={largeur}
      height={hauteur}
      role="img"
      aria-label={`Nuage de ${points.length} points : ${nomY} selon ${nomX}`}
    >
      {ticksY.map((v) => (
        <g key={`y${v}`}>
          <line x1={gauche} x2={droite} y1={y(v)} y2={y(v)} stroke="var(--color-hairline)" />
          <text
            x={gauche - 8}
            y={y(v)}
            dy="0.35em"
            textAnchor="end"
            className="fill-body text-slide-axis tabular-nums"
          >
            {formaterNombre(v, { compactDes: 1000 })}
          </text>
        </g>
      ))}
      {ticksX.map((v) => (
        <text
          key={`x${v}`}
          x={x(v)}
          y={bas + 8}
          dy="0.71em"
          textAnchor="middle"
          className="fill-body text-slide-axis tabular-nums"
        >
          {formaterNombre(v, { compactDes: 1000 })}
        </text>
      ))}
      <text x={gauche} y={16} className="fill-body text-slide-axis">
        {uniteY ? `${nomY} (${uniteY})` : nomY}
      </text>
      <text x={droite} y={hauteur - 4} textAnchor="end" className="fill-body text-slide-axis">
        {uniteX ? `${nomX} (${uniteX})` : nomX}
      </text>
      {reperes.map((r) => (
        <g key={r.libelle} data-repere>
          <line x1={gauche} x2={droite} y1={y(r.valeur)} y2={y(r.valeur)} {...TRAIT} />
          <text x={gauche + 8} y={y(r.valeur) - 6} className="fill-body text-slide-axis">
            {`${r.libelle} : ${formaterNombre(r.valeur)}`}
          </text>
        </g>
      ))}
      {diagonale ? (
        <g data-diagonale>
          <line x1={x(x0)} y1={y(y0)} x2={x(x1)} y2={y(y1)} {...TRAIT} />
          <text
            x={x(x0 + (x1 - x0) * 0.86)}
            y={y(y0 + (y1 - y0) * 0.86) - 10}
            textAnchor="end"
            className="fill-body text-slide-axis"
          >
            {diagonale}
          </text>
        </g>
      ) : null}
      {points.map((p, i) => (
        <g key={`${i}-${p.libelle}`}>
          <circle
            cx={x(p.x)}
            cy={y(p.y)}
            r={RAYON}
            fill={couleurSerie(0)}
            stroke="var(--color-canvas)"
            strokeWidth={1.5}
          >
            <title>
              {`${p.libelle} : ${formaterValeur(p.x, uniteX, { compactDes: SEUIL_COMPACT })} ; ${formaterValeur(p.y, uniteY, { compactDes: SEUIL_COMPACT })}`}
            </title>
          </circle>
          {libelles ? (
            <text
              x={x(p.x) + RAYON + 4}
              y={y(p.y)}
              dy="0.35em"
              className="fill-ink text-slide-axis"
            >
              {p.libelle}
            </text>
          ) : null}
        </g>
      ))}
    </svg>
  );
}
