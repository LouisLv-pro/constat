import { useMemo, type ReactElement } from "react";
import { Bar, CartesianGrid, ComposedChart, Line, XAxis, YAxis } from "recharts";
import { ChartTooltip, type ChartConfig } from "@/components/ui/chart";
import { formaterValeur, uniteDe } from "../../format";
import {
  CARACTERE_GRADUATION,
  couleurSerie,
  graduations,
  graduationsAlignees,
  largeurAxeValeurs,
  lignesGraphique,
  pasLibelles,
  pointsAMarquer,
} from "../../graphiques";
import type { DonneesSeries, Encodage } from "../../types";
import { tickCategorieHorizontal, tickValeur } from "../etiquettes";
import { CadreGraphique, contenuInfobulle, useStatique } from "../rendu";

/** Libellés de catégorie en `slide-axis` (16 px), à 8 px de l'axe. */
const HAUTEUR_AXE_CATEGORIES = 36;
/** Place d'un libellé de période (« sept. 2025 », 16 px) et de son espace. */
const LARGEUR_LIBELLE = 112;
/** Ligne de quadrillage la plus haute : la graduation du haut y garde sa demi-hauteur. */
const MARGE_HAUT = 10;

/**
 * Deux mesures d'échelles différentes (spec 57) : `series[0]` en colonnes sur l'axe de gauche,
 * qui part de zéro ; `series[1]` en courbe sur l'axe de droite, avec autant de graduations que
 * l'axe de gauche pour que chacune tombe sur une ligne du quadrillage. Chaque axe porte l'unité
 * et la couleur de sa série ; l'en-tête nomme les deux séries avec leur forme.
 */
export function BarresCourbe({
  donnees,
  encodage,
  largeur,
  hauteur,
}: {
  donnees: DonneesSeries;
  encodage: Encodage;
  largeur: number;
  hauteur: number;
}) {
  const statique = useStatique();
  const lignes = useMemo(() => lignesGraphique(donnees), [donnees]);
  const barres = donnees.series[0];
  const courbe = donnees.series[1];
  const uniteBarres = uniteDe(encodage, 0, barres?.nom);
  const uniteCourbe = uniteDe(encodage, 1, courbe?.nom);
  const ticksGauche = useMemo(() => graduations(barres?.valeurs ?? [], 5, true), [barres]);
  const ticksDroite = useMemo(
    () => graduationsAlignees(courbe?.valeurs ?? [], ticksGauche.length),
    [courbe, ticksGauche.length],
  );
  const formaterGauche = (v: number) => formaterValeur(v, uniteBarres, { compactDes: 1000 });
  const formaterDroite = (v: number) => formaterValeur(v, uniteCourbe, { compactDes: 1000 });
  const largeurGauche = largeurAxeValeurs(ticksGauche.map(formaterGauche));
  const largeurDroite = largeurAxeValeurs(ticksDroite.map(formaterDroite));
  const largeurTrace = largeur - largeurGauche - largeurDroite;
  const largeurCategorie = largeurTrace / Math.max(1, donnees.categories.length);
  const pas = pasLibelles(donnees.categories.length, largeurTrace, LARGEUR_LIBELLE);
  // Libellés coupés selon la place réelle : la largeur des `pas` catégories qu'un libellé couvre.
  const maxCar = Math.max(4, Math.floor((largeurCategorie * pas - 8) / CARACTERE_GRADUATION));
  const marques = pointsAMarquer(courbe?.valeurs ?? []);
  const config: ChartConfig = {
    s0: { label: barres?.nom ?? "" },
    s1: { label: courbe?.nom ?? "" },
  };

  return (
    <CadreGraphique largeur={largeur} hauteur={hauteur} config={config}>
      {(dimensions) => (
        <ComposedChart
          {...dimensions}
          data={lignes}
          margin={{ top: MARGE_HAUT, right: 0, bottom: 0, left: 0 }}
          barCategoryGap="24%"
          accessibilityLayer={!statique}
        >
          <CartesianGrid vertical={false} yAxisId="gauche" stroke="var(--color-hairline)" />
          <XAxis
            dataKey="categorie"
            axisLine={false}
            tickLine={false}
            interval={pas - 1}
            height={HAUTEUR_AXE_CATEGORIES}
            tick={tickCategorieHorizontal(maxCar, null)}
          />
          <YAxis
            yAxisId="gauche"
            orientation="left"
            width={largeurGauche}
            axisLine={false}
            tickLine={false}
            ticks={ticksGauche}
            domain={[ticksGauche[0] ?? 0, ticksGauche.at(-1) ?? 1]}
            tick={tickValeur(formaterGauche, { couleur: couleurSerie(0) })}
          />
          <YAxis
            yAxisId="droite"
            orientation="right"
            width={largeurDroite}
            axisLine={false}
            tickLine={false}
            ticks={ticksDroite}
            domain={[ticksDroite[0] ?? 0, ticksDroite.at(-1) ?? 1]}
            tick={tickValeur(formaterDroite, { ancre: "start", couleur: couleurSerie(1) })}
          />
          {statique ? null : (
            <ChartTooltip
              isAnimationActive={false}
              cursor={{ fill: "var(--color-canvas-soft-2)" }}
              content={contenuInfobulle((v, cle) =>
                formaterValeur(v, cle === "s1" ? uniteCourbe : uniteBarres),
              )}
            />
          )}
          <Bar
            yAxisId="gauche"
            dataKey="s0"
            name={barres?.nom ?? ""}
            fill={couleurSerie(0)}
            radius={[4, 4, 0, 0]}
            maxBarSize={48}
            isAnimationActive={false}
          />
          <Line
            yAxisId="droite"
            type="linear"
            dataKey="s1"
            name={courbe?.nom ?? ""}
            stroke={couleurSerie(1)}
            strokeWidth={2}
            connectNulls={false}
            dot={pointCourbe(marques, couleurSerie(1))}
            activeDot={statique ? false : { r: 5, stroke: "var(--color-canvas)", strokeWidth: 2 }}
            isAnimationActive={false}
          />
        </ComposedChart>
      )}
    </CadreGraphique>
  );
}

function pointCourbe(marques: Set<number>, couleur: string) {
  return function Point(props: { cx?: number; cy?: number; index?: number }): ReactElement {
    const { cx, cy, index = -1 } = props;
    if (!marques.has(index) || cx === undefined || cy === undefined) return <g key={index} />;
    return (
      <circle
        key={index}
        cx={cx}
        cy={cy}
        r={4}
        fill={couleur}
        stroke="var(--color-canvas)"
        strokeWidth={2}
      />
    );
  };
}

/** Légende de l'en-tête : chaque série avec sa forme (une barre, un trait) et son unité. */
export function LegendeBarresCourbe({
  donnees,
  encodage,
}: {
  donnees: DonneesSeries;
  encodage: Encodage;
}) {
  const series = donnees.series.slice(0, 2);
  return (
    <ul className="flex min-w-0 shrink justify-end gap-x-4 overflow-hidden text-slide-axis text-body">
      {series.map((serie, i) => {
        const unite = uniteDe(encodage, i, serie.nom);
        return (
          <li key={`${i}-${serie.nom}`} className="flex min-w-0 shrink items-center gap-2">
            {i === 0 ? (
              <span
                aria-hidden
                className="h-3 w-2 shrink-0 rounded-t-xs"
                style={{ background: couleurSerie(0) }}
              />
            ) : (
              <span
                aria-hidden
                className="h-0.5 w-4 shrink-0 rounded-full"
                style={{ background: couleurSerie(1) }}
              />
            )}
            <span className="min-w-0 truncate" title={serie.nom}>
              {serie.nom}
            </span>
            <span className="shrink-0 text-body">
              {unite ? `en ${unite}, ` : ""}
              {i === 0 ? "à gauche" : "à droite"}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
