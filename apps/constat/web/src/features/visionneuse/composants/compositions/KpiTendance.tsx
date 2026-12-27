import { useMemo, type ReactElement, type ReactNode } from "react";
import { Line, LineChart, XAxis, YAxis } from "recharts";
import { cn } from "../../classes";
import {
  SEUIL_COMPACT_TUILE,
  flecheEcart,
  formaterNombre,
  formaterValeur,
  libelleCategorie,
  texteEcart,
  texteEvolution,
  uniteDe,
} from "../../format";
import {
  couleurSerie,
  dernierPoint,
  pointsAMarquer,
  sensContribution,
  type Sens,
} from "../../graphiques";
import type { DonneesKpiTendance, Encodage, Polarite } from "../../types";
import { CadreGraphique, TexteCoupe } from "../rendu";

/** Texte de l'écart : couleur de sens (jetons fixes, jamais la marque) ; neutre au ton du corps. */
const CLASSES_SENS: Record<Sens, string> = {
  favorable: "text-trend-favorable",
  defavorable: "text-trend-unfavorable",
  neutre: "text-body",
};

/** Hauteurs fixes des lignes au-dessus de la courbe (libellé, chiffre, écart, écarts entre eux). */
const HAUTEUR_LIBELLE = 28;
const HAUTEUR_ECART = 30;
const ECARTS = 8 + 16 + 24;
const HAUTEUR_AXE = 32;
const HAUTEUR_COURBE_MAX = 180;

/**
 * Un indicateur et sa tendance (spec 57) : la dernière valeur en grand, sa période, l'écart avec
 * la précédente (flèche et signe, en couleur de sens selon la polarité), puis la courbe en petit,
 * sans axe des valeurs, première et dernière période seulement, le dernier point marqué. Tout est
 * calculé par Python ; le web ne fait que formater.
 */
export function KpiTendance({
  donnees,
  encodage,
  polarite,
  largeur,
  hauteur,
}: {
  donnees: DonneesKpiTendance;
  encodage: Encodage;
  polarite: Polarite | null;
  largeur: number;
  hauteur: number;
}) {
  const unite = uniteDe(encodage, 0);
  const grand = hauteur >= 400 && largeur >= 640;
  const hauteurChiffre = grand ? 112 : 64;
  // La courbe reste petite : elle prend la place qui reste, sans dépasser `HAUTEUR_COURBE_MAX`.
  const hauteurCourbe = Math.min(
    HAUTEUR_COURBE_MAX,
    Math.max(72, hauteur - HAUTEUR_LIBELLE - hauteurChiffre - HAUTEUR_ECART - ECARTS),
  );
  const nombre = formaterNombre(donnees.valeur, { compactDes: SEUIL_COMPACT_TUILE });
  const sens = sensContribution(donnees.ecart, polarite);
  const fleche = flecheEcart(donnees.ecart);

  return (
    <div className="flex h-full flex-col" style={{ width: largeur }}>
      <div style={{ height: HAUTEUR_LIBELLE }}>
        {donnees.libelle ? (
          <TexteCoupe
            texte={donnees.libelle}
            lignes={1}
            className="text-slide-subtitle text-body"
          />
        ) : null}
      </div>
      <p
        className="mt-2 flex items-baseline gap-3 font-heading text-ink tabular-nums"
        style={{ height: hauteurChiffre }}
      >
        <span className={grand ? "text-figure-xl" : "text-figure-lg"}>{nombre}</span>
        {unite && donnees.valeur !== null ? (
          <span className={cn("text-body", grand ? "text-display-lg" : "text-display-sm")}>
            {unite}
          </span>
        ) : null}
      </p>
      <p
        className="mt-4 flex min-w-0 items-baseline gap-x-3 overflow-hidden text-slide-body whitespace-nowrap"
        style={{ height: HAUTEUR_ECART }}
      >
        {donnees.periode ? (
          <span className="shrink-0 text-ink">{libelleCategorie(donnees.periode)}</span>
        ) : null}
        {donnees.ecart === null ? (
          <span className="text-body">Pas de valeur précédente</span>
        ) : (
          <>
            <span className={cn("shrink-0 font-semibold tabular-nums", CLASSES_SENS[sens])}>
              {fleche ? <span aria-hidden>{fleche} </span> : null}
              {texteEcart(donnees.ecart, unite)} ({texteEvolution(donnees.evolution_pct)})
            </span>
            <span className="min-w-0 truncate text-body tabular-nums">
              contre{" "}
              {formaterValeur(donnees.precedente, unite, { compactDes: SEUIL_COMPACT_TUILE })}
            </span>
          </>
        )}
      </p>
      <div className="mt-6">
        <Tendance
          categories={donnees.categories}
          valeurs={donnees.valeurs}
          largeur={largeur}
          hauteur={hauteurCourbe}
        />
      </div>
    </div>
  );
}

/** Courbe en petit : ni axe des valeurs ni quadrillage ; première et dernière période. */
function Tendance({
  categories,
  valeurs,
  largeur,
  hauteur,
}: {
  categories: string[];
  valeurs: (number | null)[];
  largeur: number;
  hauteur: number;
}) {
  const lignes = useMemo(
    () =>
      categories.map((categorie, j) => {
        const v = valeurs[j];
        return { categorie, s0: typeof v === "number" && Number.isFinite(v) ? v : null };
      }),
    [categories, valeurs],
  );
  const dernier = dernierPoint(valeurs);
  const marques = useMemo(() => {
    const isoles = pointsAMarquer(valeurs, 0);
    if (dernier >= 0) isoles.add(dernier);
    return isoles;
  }, [valeurs, dernier]);
  const premiere = categories[0];
  const derniere = categories.at(-1);
  const couleur = couleurSerie(0);

  return (
    <CadreGraphique largeur={largeur} hauteur={hauteur} config={{ s0: { label: "" } }}>
      {(dimensions) => (
        <LineChart
          {...dimensions}
          data={lignes}
          margin={{ top: 8, right: 8, bottom: 0, left: 8 }}
          accessibilityLayer={false}
        >
          <XAxis
            dataKey="categorie"
            axisLine={{ stroke: "var(--color-hairline)" }}
            tickLine={false}
            height={HAUTEUR_AXE}
            interval={0}
            ticks={[premiere, derniere].filter((c): c is string => c !== undefined)}
            tick={tickExtremite(premiere ?? "")}
          />
          <YAxis hide domain={["dataMin", "dataMax"]} padding={{ top: 8, bottom: 8 }} />
          <Line
            type="linear"
            dataKey="s0"
            stroke={couleur}
            strokeWidth={2}
            connectNulls={false}
            dot={pointTendance(marques, dernier, couleur)}
            activeDot={false}
            isAnimationActive={false}
          />
        </LineChart>
      )}
    </CadreGraphique>
  );
}

/** Libellé de la première période calé à gauche, de la dernière à droite : rien ne déborde. */
function tickExtremite(premiere: string) {
  return function Tick({
    x,
    y,
    payload,
  }: {
    x: number | string;
    y: number | string;
    payload: { value: unknown };
  }): ReactNode {
    const brut = String(payload.value ?? "");
    return (
      <text
        x={Number(x)}
        y={Number(y) + 4}
        dy="0.71em"
        textAnchor={brut === premiere ? "start" : "end"}
        className="text-slide-axis"
        style={{ fill: "var(--color-body)" }}
      >
        {libelleCategorie(brut)}
      </text>
    );
  };
}

function pointTendance(marques: Set<number>, dernier: number, couleur: string) {
  return function Point(props: { cx?: number; cy?: number; index?: number }): ReactElement {
    const { cx, cy, index = -1 } = props;
    if (!marques.has(index) || cx === undefined || cy === undefined) return <g key={index} />;
    const final = index === dernier;
    return (
      <circle
        key={index}
        cx={cx}
        cy={cy}
        r={final ? 5 : 3}
        fill={couleur}
        stroke="var(--color-canvas)"
        strokeWidth={2}
      />
    );
  };
}
