import { useMemo } from "react";
import {
  Bar,
  BarChart,
  Cell,
  LabelList,
  Rectangle,
  ReferenceLine,
  XAxis,
  YAxis,
  type BarShapeProps,
} from "recharts";
import { ChartTooltip } from "@/components/ui/chart";
import { SEUIL_COMPACT, formaterValeur, uniteDe } from "../../format";
import {
  CARACTERE_ETIQUETTE,
  CARACTERE_GRADUATION,
  couleurSens,
  domaineAvecZero,
  lignesGraphique,
  margeEtiquettesBarres,
} from "../../graphiques";
import type { DonneesSeries, Encodage, Polarite } from "../../types";
import { etiquetteFinDeBarre, tickCategorieVertical } from "../etiquettes";
import { CadreGraphique, contenuInfobulle, useStatique } from "../rendu";

/** Épaisseur maximale d'une barre (spec 87). */
const EPAISSEUR_MAX = 48;

/**
 * Décomposition d'un écart (spec 37) : une barre signée par modalité autour de zéro, colorée par
 * son sens (signe lu à travers la polarité), jamais par la marque. Chaque barre porte sa valeur
 * signée : le sens ne repose pas sur la couleur seule. Ni cumul ni total.
 */
export function Contributions({
  donnees,
  encodage,
  polarite,
  largeur,
  hauteur,
}: {
  donnees: DonneesSeries;
  encodage: Encodage;
  polarite: Polarite | null;
  largeur: number;
  hauteur: number;
}) {
  const statique = useStatique();
  const lignes = useMemo(() => lignesGraphique(donnees), [donnees]);
  const serie = donnees.series[0];
  const nom = serie?.nom ?? "";
  const unite = uniteDe(encodage, 0, nom);
  const largeurAxe = Math.min(200, Math.round(largeur * 0.26));
  const bande = hauteur / Math.max(1, donnees.categories.length);
  const epaisseur = Math.max(6, Math.min(EPAISSEUR_MAX, Math.round(bande * 0.62)));
  const formater = (v: number | null) =>
    formaterValeur(v, unite, { compactDes: SEUIL_COMPACT, signe: true });

  const margeDroite = margeEtiquettesBarres((serie?.valeurs ?? []).map(formater));
  // Les valeurs négatives s'écrivent à gauche de leur barre : le domaine leur laisse la place
  // réelle de la plus longue (`slide-value`, 18 px), sans chevaucher les catégories.
  const [bas, haut] = domaineAvecZero(serie?.valeurs ?? [], 0.26);
  const negatives = (serie?.valeurs ?? []).filter((v): v is number => v !== null && v < 0);
  const placeNegatives = Math.max(
    0,
    ...negatives.map((v) => [...formater(v)].length * CARACTERE_ETIQUETTE + 16),
  );
  const part = Math.min(0.6, placeNegatives / Math.max(1, largeur - largeurAxe - margeDroite));
  const domaine: [number, number] =
    negatives.length === 0
      ? [bas, haut]
      : [Math.min(bas, (Math.min(...negatives) - part * haut) / (1 - part)), haut];

  return (
    <CadreGraphique largeur={largeur} hauteur={hauteur} config={{ s0: { label: nom } }}>
      {(dimensions) => (
        <BarChart
          {...dimensions}
          data={lignes}
          layout="vertical"
          margin={{ top: 0, right: margeDroite, bottom: 0, left: 0 }}
          accessibilityLayer={!statique}
        >
          <XAxis type="number" hide domain={domaine} />
          <YAxis
            type="category"
            dataKey="categorie"
            width={largeurAxe}
            axisLine={false}
            tickLine={false}
            interval={0}
            tick={tickCategorieVertical(Math.floor((largeurAxe - 12) / CARACTERE_GRADUATION), null)}
          />
          <ReferenceLine x={0} stroke="var(--color-mute)" strokeWidth={1} />
          {statique ? null : (
            <ChartTooltip
              isAnimationActive={false}
              cursor={{ fill: "var(--color-canvas-soft-2)" }}
              content={contenuInfobulle((v) => formaterValeur(v, unite, { signe: true }))}
            />
          )}
          <Bar
            dataKey="s0"
            name={nom}
            barSize={epaisseur}
            shape={barreSignee}
            isAnimationActive={false}
          >
            {lignes.map((ligne) => (
              <Cell key={ligne.categorie} fill={couleurSens(ligne.s0 ?? null, polarite)} />
            ))}
            <LabelList dataKey="s0" content={etiquetteFinDeBarre(formater)} />
          </Bar>
        </BarChart>
      )}
    </CadreGraphique>
  );
}

/** Barre arrondie du côté de sa valeur, jamais du côté de zéro. */
export function barreSignee(props: BarShapeProps) {
  const largeur = Number(props.width ?? 0);
  const x = Number(props.x ?? 0);
  const gauche = Math.min(x, x + largeur);
  const valeur = Array.isArray(props.value) ? props.value[1] : props.value;
  const negative = typeof valeur === "number" && valeur < 0;
  return (
    <Rectangle
      {...props}
      x={gauche}
      width={Math.abs(largeur)}
      radius={negative ? [4, 0, 0, 4] : [0, 4, 4, 0]}
    />
  );
}
