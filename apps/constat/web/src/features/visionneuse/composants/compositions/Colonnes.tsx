import { useMemo } from "react";
import { Bar, BarChart, CartesianGrid, Cell, LabelList, XAxis, YAxis } from "recharts";
import { ChartTooltip, type ChartConfig } from "@/components/ui/chart";
import { formaterNombre, formaterValeur, uniteDe } from "../../format";
import {
  CARACTERE_GRADUATION,
  MAX_VALEURS_ECRITES,
  cleSerie,
  couleurCategorie,
  couleurSerie,
  graduations,
  largeurAxeValeurs,
  lignesGraphique,
  miseEnAvantPresente,
  pasLibelles,
} from "../../graphiques";
import type { DonneesSeries, Echelle, Encodage } from "../../types";
import { etiquetteHautDeColonne, tickCategorieHorizontal, tickValeur } from "../etiquettes";
import { CadreGraphique, contenuInfobulle, useStatique } from "../rendu";

/** Libellés de catégorie en `slide-axis` (16 px), à 8 px de l'axe. */
const HAUTEUR_AXE_CATEGORIES = 36;
/** En dessous de cette largeur de colonne, les libellés ne s'affichent plus tous. */
const LARGEUR_LIBELLE_MIN = 72;
/** Place au-dessus de la plus haute colonne pour sa valeur écrite (`slide-value`, 18 px). */
const MARGE_VALEURS = 32;
/** Épaisseur maximale d'une barre (spec 87). */
const EPAISSEUR_MAX = 48;

/**
 * Colonnes verticales de plusieurs séries, côte à côte (`barres_groupees`) ou empilées
 * (`barres_empilees`). Axe des valeurs discret et quadrillage horizontal léger ; la légende est
 * au-dessus du graphique (`EnTeteGraphique`).
 */
export function Colonnes({
  donnees,
  encodage,
  miseEnAvant,
  largeur,
  hauteur,
  empilees,
  echelle = null,
}: {
  donnees: DonneesSeries;
  encodage: Encodage;
  miseEnAvant: string | null;
  largeur: number;
  hauteur: number;
  empilees: boolean;
  echelle?: Echelle | null;
}) {
  const statique = useStatique();
  const lignes = useMemo(() => lignesGraphique(donnees), [donnees]);
  const cite = miseEnAvantPresente(donnees.categories, miseEnAvant);
  const ticks = useMemo(() => {
    const min = echelle?.min;
    const max = echelle?.max;
    if (typeof min === "number" && typeof max === "number" && max > min) {
      const dans = graduations([min, max], 5).filter((v) => v >= min && v <= max);
      return dans.length >= 2 ? dans : [min, max];
    }
    const totaux = empilees
      ? donnees.categories.map((_, j) =>
          donnees.series.reduce((somme, s) => somme + (s.valeurs[j] ?? 0), 0),
        )
      : donnees.series.flatMap((s) => s.valeurs);
    return graduations(totaux, 5, true);
  }, [donnees, empilees, echelle]);
  // L'unité commune est écrite une fois, dans l'en-tête du graphique : les graduations n'ont
  // que le nombre, et l'axe prend la largeur de la plus longue.
  const libellesAxe = useMemo(
    () => ticks.map((v) => formaterNombre(v, { compactDes: 1000 })),
    [ticks],
  );
  const largeurAxe = largeurAxeValeurs(libellesAxe);
  const largeurCategorie = (largeur - largeurAxe) / Math.max(1, donnees.categories.length);
  // Colonnes étroites (beaucoup de périodes) : un libellé sur `pas`, chacun lisible en entier.
  const pas =
    largeurCategorie < LARGEUR_LIBELLE_MIN
      ? pasLibelles(donnees.categories.length, largeur - largeurAxe, LARGEUR_LIBELLE_MIN + 28)
      : 1;
  // Libellés coupés selon la place réelle : la largeur des `pas` colonnes qu'un libellé couvre.
  const maxCar = Math.max(4, Math.floor((largeurCategorie * pas - 8) / CARACTERE_GRADUATION));
  // Spec 87 : une valeur écrite par colonne dessinée (groupées : chaque barre ; empilées : le
  // total de chaque pile), tant qu'il y en a 24 au plus.
  const nombreValeurs = empilees
    ? donnees.categories.length
    : donnees.series.reduce((n, s) => n + s.valeurs.filter((v) => v !== null).length, 0);
  const avecValeurs = nombreValeurs <= MAX_VALEURS_ECRITES;
  const formaterValeurEcrite = (v: number) => formaterNombre(v, { compactDes: 1000 });
  // Empilées : le total s'écrit au-dessus du segment non nul le plus haut de la pile.
  const sommetPile = (index: number): number =>
    donnees.series.reduce((sommet, s, k) => ((s.valeurs[index] ?? null) === null ? sommet : k), -1);
  const totalPile = (index: number): number | null => {
    const valeurs = donnees.series.map((s) => s.valeurs[index] ?? null);
    if (valeurs.every((v) => v === null)) return null;
    return valeurs.reduce<number>((somme, v) => somme + (v ?? 0), 0);
  };
  const config: ChartConfig = Object.fromEntries(
    donnees.series.map((s, i) => [cleSerie(i), { label: s.nom }]),
  );
  const derniere = donnees.series.length - 1;

  return (
    <CadreGraphique largeur={largeur} hauteur={hauteur} config={config}>
      {(dimensions) => (
        <BarChart
          {...dimensions}
          data={lignes}
          margin={{ top: avecValeurs ? MARGE_VALEURS : 8, right: 0, bottom: 0, left: 0 }}
          barGap={avecValeurs && !empilees ? 4 : 2}
          // Groupées avec valeurs écrites : colonnes plus larges, chaque valeur tient au-dessus
          // de la sienne.
          barCategoryGap={empilees ? "28%" : avecValeurs ? "12%" : "20%"}
          accessibilityLayer={!statique}
        >
          <CartesianGrid vertical={false} stroke="var(--color-hairline)" />
          <XAxis
            dataKey="categorie"
            axisLine={false}
            tickLine={false}
            interval={pas - 1}
            height={HAUTEUR_AXE_CATEGORIES}
            tick={tickCategorieHorizontal(maxCar, cite)}
          />
          <YAxis
            width={largeurAxe}
            axisLine={false}
            tickLine={false}
            ticks={ticks}
            domain={[echelle?.min ?? ticks[0] ?? 0, echelle?.max ?? ticks.at(-1) ?? 1]}
            tick={tickValeur((v) => formaterNombre(v, { compactDes: 1000 }))}
          />
          {statique ? null : (
            <ChartTooltip
              isAnimationActive={false}
              cursor={{ fill: "var(--color-canvas-soft-2)" }}
              content={contenuInfobulle((v, cle) =>
                formaterValeur(
                  v,
                  uniteDe(
                    encodage,
                    Number(cle.slice(1)),
                    donnees.series[Number(cle.slice(1))]?.nom,
                  ),
                ),
              )}
            />
          )}
          {donnees.series.map((serie, i) => (
            <Bar
              key={cleSerie(i)}
              dataKey={cleSerie(i)}
              name={serie.nom}
              fill={couleurSerie(i)}
              stackId={empilees ? "pile" : undefined}
              radius={empilees ? (i === derniere ? [4, 4, 0, 0] : 0) : [4, 4, 0, 0]}
              stroke={empilees ? "var(--color-canvas)" : undefined}
              strokeWidth={empilees ? 1 : 0}
              maxBarSize={EPAISSEUR_MAX}
              isAnimationActive={false}
            >
              {avecValeurs ? (
                <LabelList
                  dataKey={cleSerie(i)}
                  content={etiquetteHautDeColonne(
                    formaterValeurEcrite,
                    empilees
                      ? (index) => (sommetPile(index) === i ? totalPile(index) : null)
                      : undefined,
                  )}
                />
              ) : null}
              {cite === null
                ? null
                : lignes.map((ligne) => (
                    <Cell
                      key={ligne.categorie}
                      fill={couleurCategorie(ligne.categorie, cite, couleurSerie(i))}
                    />
                  ))}
            </Bar>
          ))}
        </BarChart>
      )}
    </CadreGraphique>
  );
}

type PropsSeries = Omit<Parameters<typeof Colonnes>[0], "empilees">;

/** `barres_groupees` : séries côte à côte par catégorie. */
export function BarresGroupees(props: PropsSeries) {
  return <Colonnes {...props} empilees={false} />;
}

/** `barres_empilees` : parts empilées par catégorie (jamais de taux ni de valeur négative). */
export function BarresEmpilees(props: PropsSeries) {
  return <Colonnes {...props} empilees />;
}
