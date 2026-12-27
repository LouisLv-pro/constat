import { useMemo, type ReactElement } from "react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  LabelList,
  Line,
  LineChart,
  ReferenceLine,
  XAxis,
  YAxis,
  type LabelProps,
} from "recharts";
import { ChartTooltip, type ChartConfig } from "@/components/ui/chart";
import {
  SEUIL_COMPACT,
  decimalesDe,
  formaterNombre,
  formaterValeur,
  libelleCategorie,
  uniteDe,
} from "../../format";
import {
  CARACTERE_ETIQUETTE,
  CARACTERE_GRADUATION,
  cleSerie,
  couleurSerie,
  dernierPoint,
  ecarterEtiquettes,
  etiquettesDirectes,
  graduations,
  largeurAxeValeurs,
  lignesGraphique,
  miseEnAvantPresente,
  pasLibelles,
  pointsAMarquer,
  tronquer,
  valeursAMontrer,
} from "../../graphiques";
import type { DonneesSeries, Echelle, Encodage, Etiquettes } from "../../types";
import {
  etiquetteTrait,
  nomAxeHorizontal,
  tickCategorieHorizontal,
  tickNombreHorizontal,
  tickValeur,
} from "../etiquettes";
import { CadreGraphique, contenuInfobulle, useStatique } from "../rendu";

const MARGE_HAUT = 16;
/** Libellés de période en `slide-axis` (16 px), à 8 px de l'axe. */
const HAUTEUR_AXE_CATEGORIES = 36;
/** Spec 113 : une ligne de plus, pour le nom d'un axe numérique. */
const HAUTEUR_AXE_NOMBRE = 58;
/** Place à droite pour les étiquettes directes (nom de série ou dernière valeur, 18 px). */
const MARGE_ETIQUETTES = 168;
const ECART_ETIQUETTES = 24;
/** Caractères d'une étiquette directe qui tiennent dans sa marge. */
const CARACTERES_ETIQUETTE = Math.floor((MARGE_ETIQUETTES - 16) / CARACTERE_ETIQUETTE);
/** Place d'un libellé de période (« sept. 2025 », 16 px) et de son espace. */
const LARGEUR_LIBELLE_PERIODE = 112;
/** Au-delà, les points d'une série reliée ne sont plus marqués (même seuil que `pointsAMarquer`). */
const POINTS_MARQUES = 24;
/** Trait d'un repère ou d'une diagonale : discret, jamais une couleur de série. */
const TRAIT = { stroke: "var(--color-mute)", strokeDasharray: "4 4", strokeWidth: 1 } as const;

/**
 * Courbes d'évolution : une ligne de 2 px par série, interrompue sur une valeur `null`, points
 * visibles s'il y en a peu (et toujours sur un point isolé), étiquette directe en bout de courbe.
 * La catégorie citée (une période) est marquée par un repère vertical.
 *
 * Spec 113 : sur un axe numérique (`donnees.axe`), chaque point est à sa valeur ; `marches` tient
 * chaque valeur jusqu'à la suivante (`escalier`) ; une bande d'incertitude, des repères et la
 * diagonale se dessinent quand Python les donne.
 */
export function Courbe({
  donnees,
  encodage,
  miseEnAvant,
  largeur,
  hauteur,
  echelle = null,
  etiquettes = undefined,
  marches = false,
}: {
  donnees: DonneesSeries;
  encodage: Encodage;
  miseEnAvant: string | null;
  largeur: number;
  hauteur: number;
  echelle?: Echelle | null;
  etiquettes?: Etiquettes;
  marches?: boolean;
}) {
  const statique = useStatique();
  const { axe, bandes, reperes, diagonale } = donnees;
  const lignes = useMemo(
    () =>
      lignesGraphique(donnees).map((ligne, j) => ({
        ...ligne,
        x: axe?.valeurs[j] ?? null,
        ...Object.fromEntries(
          (bandes ?? []).map((b, k) => [`b${k}`, intervalle(b.bas[j], b.haut[j])]),
        ),
      })),
    [donnees, axe, bandes],
  );
  const ticks = useMemo(() => {
    const min = echelle?.min;
    const max = echelle?.max;
    if (typeof min === "number" && typeof max === "number" && max > min) {
      const dans = graduations([min, max], 5).filter((v) => v >= min && v <= max);
      return dans.length >= 2 ? dans : [min, max];
    }
    return graduations(valeursAMontrer(donnees), 5);
  }, [donnees, echelle]);
  // Unité commune écrite une fois dans l'en-tête : graduations sans unité, axe à leur largeur.
  const largeurAxe = largeurAxeValeurs(ticks.map((v) => formaterNombre(v, { compactDes: 1000 })));
  const cite = miseEnAvantPresente(donnees.categories, miseEnAvant);
  const directes = etiquettesDirectes(etiquettes, donnees.series.length);
  const seule = donnees.series.length === 1;
  const bas = echelle?.min ?? ticks[0] ?? 0;
  const haut = echelle?.max ?? ticks.at(-1) ?? 1;
  const hauteurAxe = axe ? HAUTEUR_AXE_NOMBRE : HAUTEUR_AXE_CATEGORIES;

  // Positions des étiquettes directes, calculées sur le domaine fixé par les graduations, puis
  // écartées pour ne pas se chevaucher.
  const positionsEtiquettes = useMemo(() => {
    const hautZone = MARGE_HAUT;
    const basZone = hauteur - hauteurAxe;
    const derniers = donnees.series.map((s) => dernierPoint(s.valeurs));
    const positions = donnees.series.map((s, i) => {
      const v = s.valeurs[derniers[i] ?? -1] ?? bas;
      return hautZone + ((haut - v) / (haut - bas || 1)) * (basZone - hautZone);
    });
    return {
      derniers,
      positions: ecarterEtiquettes(positions, ECART_ETIQUETTES, hautZone, basZone),
    };
  }, [donnees, hauteur, hauteurAxe, bas, haut]);

  const config: ChartConfig = Object.fromEntries(
    donnees.series.map((s, i) => [cleSerie(i), { label: s.nom }]),
  );
  // Le premier libellé est centré sur le premier point : une date longue (« 27 janv. 2025 ») déborde à
  // gauche d'un axe étroit, et se coupait.
  const premier = libelleCategorie(donnees.categories[0] ?? "").length * CARACTERE_GRADUATION;
  const retrait = Math.max(0, Math.ceil(premier / 2 - largeurAxe));
  const largeurTrace = largeur - retrait - largeurAxe - (directes ? MARGE_ETIQUETTES : 16);
  const pasCategories = pasLibelles(
    donnees.categories.length,
    largeurTrace,
    LARGEUR_LIBELLE_PERIODE,
  );
  // Libellés coupés selon la place réelle (comme `Colonnes`) : la largeur des `pasCategories`
  // périodes qu'un libellé couvre.
  const maxCar = Math.max(
    4,
    Math.floor(
      ((largeurTrace / Math.max(1, donnees.categories.length)) * pasCategories - 8) /
        CARACTERE_GRADUATION,
    ),
  );
  // Avec une diagonale, les deux axes ont les mêmes bornes : `y = x` va d'un coin à l'autre.
  const gauche = diagonale ? bas : (axe?.valeurs[0] ?? 0);
  const droite = diagonale ? haut : (axe?.valeurs.at(-1) ?? 1);
  // Un libellé tiré du nom porte parfois déjà son unité (« Taux de rappel (%) »).
  const unite = axe?.unite ? `(${axe.unite})` : "";
  const nomAxe = axe ? (axe.libelle.endsWith(unite) ? axe.libelle : `${axe.libelle} ${unite}`) : "";
  const type = marches ? "stepAfter" : "linear";
  // Une bande est une aire : seul le graphique composé la dessine avec des lignes.
  const Cadre = bandes ? ComposedChart : LineChart;

  return (
    <CadreGraphique largeur={largeur} hauteur={hauteur} config={config}>
      {(dimensions) => (
        <Cadre
          {...dimensions}
          data={lignes}
          margin={{
            top: MARGE_HAUT,
            right: directes ? MARGE_ETIQUETTES : 16,
            bottom: 0,
            left: retrait,
          }}
          accessibilityLayer={!statique}
        >
          <CartesianGrid vertical={false} stroke="var(--color-hairline)" />
          {axe ? (
            <XAxis
              type="number"
              dataKey="x"
              axisLine={false}
              tickLine={false}
              height={hauteurAxe}
              domain={[gauche, droite]}
              ticks={graduations([gauche, droite], 6).filter((v) => v >= gauche && v <= droite)}
              tick={tickNombreHorizontal}
              label={nomAxeHorizontal(nomAxe)}
            />
          ) : (
            <XAxis
              dataKey="categorie"
              axisLine={false}
              tickLine={false}
              height={hauteurAxe}
              interval={pasCategories - 1}
              tick={tickCategorieHorizontal(maxCar, cite)}
            />
          )}
          <YAxis
            width={largeurAxe}
            axisLine={false}
            tickLine={false}
            ticks={ticks}
            domain={[bas, haut]}
            tick={tickValeur((v) => formaterNombre(v, { compactDes: 1000 }))}
          />
          {(bandes ?? []).map((bande, k) => (
            <Area
              key={`b${k}`}
              data-bande={bande.serie}
              type={type}
              dataKey={`b${k}`}
              stroke="none"
              fill={couleurSerie(bande.serie)}
              fillOpacity={0.15}
              connectNulls={axe?.relie === true}
              activeDot={false}
              tooltipType="none"
              legendType="none"
              isAnimationActive={false}
            />
          ))}
          {cite === null ? null : <ReferenceLine x={cite} {...TRAIT} />}
          {(reperes ?? []).map((repere) => (
            <ReferenceLine
              key={repere.libelle}
              y={repere.valeur}
              {...TRAIT}
              label={etiquetteTrait(`${repere.libelle} : ${formaterNombre(repere.valeur)}`)}
            />
          ))}
          {diagonale ? (
            <ReferenceLine
              segment={[
                { x: gauche, y: gauche },
                { x: droite, y: droite },
              ]}
              {...TRAIT}
              label={etiquetteTrait(diagonale, true)}
            />
          ) : null}
          {statique ? null : (
            <ChartTooltip
              isAnimationActive={false}
              cursor={{ stroke: "var(--color-mute)", strokeWidth: 1 }}
              content={contenuInfobulle(
                (v, cle) =>
                  formaterValeur(
                    v,
                    uniteDe(
                      encodage,
                      Number(cle.slice(1)),
                      donnees.series[Number(cle.slice(1))]?.nom,
                    ),
                  ),
                axe ? (x) => `${axe.libelle} : ${formaterValeur(x, axe.unite)}` : undefined,
              )}
            />
          )}
          {donnees.series.map((serie, i) => {
            const couleur = couleurSerie(i);
            // Des points sur un escalier cacheraient ses marches ; un point isolé reste marqué.
            const marques = axe?.relie
              ? pointsRelies(serie.valeurs, marches)
              : pointsAMarquer(serie.valeurs, marches ? 0 : undefined);
            const formater = (v: number | null) =>
              formaterValeur(v, uniteDe(encodage, i, serie.nom), {
                compactDes: SEUIL_COMPACT,
                decimales: decimalesDe(encodage, i),
              });
            return (
              <Line
                key={cleSerie(i)}
                type={type}
                dataKey={cleSerie(i)}
                name={serie.nom}
                stroke={couleur}
                strokeWidth={2}
                connectNulls={axe?.relie === true}
                dot={pointCourbe(marques, couleur)}
                activeDot={
                  statique ? false : { r: 5, stroke: "var(--color-canvas)", strokeWidth: 2 }
                }
                isAnimationActive={false}
              >
                {directes ? (
                  <LabelList
                    dataKey={cleSerie(i)}
                    content={etiquetteBout(
                      positionsEtiquettes.derniers[i] ?? -1,
                      positionsEtiquettes.positions[i] ?? 0,
                      seule ? (v) => formater(v) : () => tronquer(serie.nom, CARACTERES_ETIQUETTE),
                    )}
                  />
                ) : null}
              </Line>
            );
          })}
        </Cadre>
      )}
    </CadreGraphique>
  );
}

/**
 * Points marqués d'une série dont les trous sont reliés : tous s'il y en a peu, sinon aucun. Un trou
 * n'y isole pas un point, sauf quand la série n'en a qu'un.
 */
function pointsRelies(valeurs: readonly (number | null)[], marches: boolean): Set<number> {
  const presents = valeurs.flatMap((v, i) => (v === null ? [] : [i]));
  return new Set(presents.length <= (marches ? 1 : POINTS_MARQUES) ? presents : []);
}

/** Les deux bornes d'une bande à un point de l'axe ; une borne absente interrompt la bande. */
function intervalle(
  bas: number | null | undefined,
  haut: number | null | undefined,
): [number, number] | null {
  return typeof bas === "number" && typeof haut === "number" ? [bas, haut] : null;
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
        r={3.5}
        fill={couleur}
        stroke="var(--color-canvas)"
        strokeWidth={1.5}
      />
    );
  };
}

function etiquetteBout(index: number, y: number, texte: (valeur: number | null) => string) {
  return function Etiquette(props: LabelProps): ReactElement {
    if (props.index !== index) return <g />;
    const valeur = typeof props.value === "number" ? props.value : null;
    return (
      <text
        x={Number(props.x ?? 0) + 12}
        y={y}
        dy="0.35em"
        className="fill-ink text-slide-value font-semibold"
      >
        {texte(valeur)}
      </text>
    );
  };
}
