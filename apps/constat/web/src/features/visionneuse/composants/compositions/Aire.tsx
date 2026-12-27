import { useMemo } from "react";
import { formaterNombre, libelleCategorie, uniteDe } from "../../format";
import {
  CARACTERE_GRADUATION,
  couleurSerie,
  graduations,
  largeurAxeValeurs,
  miseEnAvantPresente,
  pasLibelles,
  tronquer,
} from "../../graphiques";
import type { DonneesSeries, Echelle, Encodage } from "../../types";

const MARGE_HAUT = 16;
/** Libellés de période en `slide-axis` (16 px). */
const HAUTEUR_AXE_CATEGORIES = 36;
/** Place d'un libellé de période (« sept. 2025 », 16 px) et de son espace. */
const LARGEUR_LIBELLE = 112;

/**
 * `aire` (spec 76) : aires empilées, sans dégradé, palette des séries. Les périodes sont sans
 * trou (le serveur ne propose l'aire que dans ce cas) ; une série manquante vaut `null`.
 * Tracé SVG direct : les surfaces gardent un simple `path`, sans dimensions ni dégradé.
 */
export function Aire({
  donnees,
  encodage,
  miseEnAvant,
  largeur,
  hauteur,
  echelle = null,
}: {
  donnees: DonneesSeries;
  encodage: Encodage;
  miseEnAvant: string | null;
  largeur: number;
  hauteur: number;
  echelle?: Echelle | null;
}) {
  const totaux = useMemo(
    () =>
      donnees.categories.map((_, j) =>
        donnees.series.reduce((somme, serie) => somme + (serie.valeurs[j] ?? 0), 0),
      ),
    [donnees],
  );
  const ticks = useMemo(() => {
    const min = echelle?.min;
    const max = echelle?.max;
    if (typeof min === "number" && typeof max === "number" && max > min) {
      const dans = graduations([min, max], 5).filter((v) => v >= min && v <= max);
      return dans.length >= 2 ? dans : [min, max];
    }
    return graduations(totaux, 5, true);
  }, [totaux, echelle]);
  const formaterTick = (v: number) => formaterNombre(v, { compactDes: 1000 });
  const largeurAxe = largeurAxeValeurs(ticks.map(formaterTick));
  const bas = echelle?.min ?? ticks[0] ?? 0;
  const haut = echelle?.max ?? ticks.at(-1) ?? 1;
  const largeurTrace = Math.max(1, largeur - largeurAxe - 16);
  const hauteurTrace = Math.max(1, hauteur - MARGE_HAUT - HAUTEUR_AXE_CATEGORIES);
  const pasCategories = pasLibelles(donnees.categories.length, largeurTrace, LARGEUR_LIBELLE);
  const cite = miseEnAvantPresente(donnees.categories, miseEnAvant);
  const unite = uniteDe(encodage, 0, donnees.series[0]?.nom);
  const x = (index: number) => {
    const n = donnees.categories.length;
    return largeurAxe + (n <= 1 ? largeurTrace / 2 : (index / (n - 1)) * largeurTrace);
  };
  const y = (valeur: number) => MARGE_HAUT + ((haut - valeur) / (haut - bas || 1)) * hauteurTrace;

  const cumul = donnees.categories.map(() => 0);
  const surfaces = donnees.series.map((serie, i) => {
    const basPoints: [number, number][] = [];
    const hautPoints: [number, number][] = [];
    serie.valeurs.forEach((valeur, j) => {
      const precedent = cumul[j] ?? 0;
      const courant = precedent + (valeur ?? 0);
      cumul[j] = courant;
      basPoints.push([x(j), y(precedent)]);
      hautPoints.push([x(j), y(courant)]);
    });
    const trace = [
      ...hautPoints.map(([px, py], k) => `${k === 0 ? "M" : "L"}${px.toFixed(2)},${py.toFixed(2)}`),
      ...[...basPoints].reverse().map(([px, py]) => `L${px.toFixed(2)},${py.toFixed(2)}`),
      "Z",
    ].join(" ");
    return { nom: serie.nom, trace, couleur: couleurSerie(i) };
  });
  // Libellés coupés selon la place réelle : la largeur des `pasCategories` périodes couvertes.
  const maxCar = Math.max(
    4,
    Math.floor(
      ((largeurTrace / Math.max(1, donnees.categories.length)) * pasCategories - 8) /
        CARACTERE_GRADUATION,
    ),
  );
  const majeurIndex = Math.max(
    -1,
    donnees.categories.findIndex((categorie) => categorie === cite),
  );

  return (
    <svg
      width={largeur}
      height={hauteur}
      viewBox={`0 0 ${largeur} ${hauteur}`}
      role="img"
      aria-label={unite ? `Aires empilées, en ${unite}` : "Aires empilées"}
      className="text-slide-axis"
    >
      {ticks.map((tick) => (
        <line
          key={tick}
          x1={largeurAxe}
          x2={largeurAxe + largeurTrace}
          y1={y(tick)}
          y2={y(tick)}
          stroke="var(--color-hairline)"
        />
      ))}
      {ticks.map((tick) => (
        <text
          key={tick}
          x={largeurAxe - 8}
          y={y(tick)}
          dy="0.35em"
          textAnchor="end"
          className="fill-body text-slide-axis tabular-nums"
        >
          {formaterTick(tick)}
        </text>
      ))}
      {surfaces.map((surface) => (
        <path
          key={surface.nom}
          d={surface.trace}
          fill={surface.couleur}
          fillOpacity={0.3}
          stroke={surface.couleur}
          strokeWidth={2}
        />
      ))}
      {majeurIndex >= 0 ? (
        <line
          x1={x(majeurIndex)}
          x2={x(majeurIndex)}
          y1={MARGE_HAUT}
          y2={MARGE_HAUT + hauteurTrace}
          stroke="var(--color-mute)"
          strokeDasharray="4 4"
          strokeWidth={1}
        />
      ) : null}
      {donnees.categories.map((categorie, i) =>
        i % pasCategories === 0 ? (
          <text
            key={`${i}-${categorie}`}
            x={x(i)}
            y={hauteur - 8}
            // Première et dernière périodes calées sur les bords du tracé : rien ne déborde.
            textAnchor={i === 0 ? "start" : i === donnees.categories.length - 1 ? "end" : "middle"}
            className={
              categorie === cite
                ? "fill-ink text-slide-axis font-semibold"
                : "fill-body text-slide-axis"
            }
          >
            {tronquer(libelleCategorie(categorie), maxCar)}
          </text>
        ) : null,
      )}
    </svg>
  );
}
