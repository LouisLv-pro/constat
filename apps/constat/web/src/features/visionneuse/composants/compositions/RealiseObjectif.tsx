import { useMemo } from "react";
import { Bar, BarChart, Cell, XAxis, YAxis, useXAxisScale, useYAxisScale } from "recharts";
import { ChartTooltip } from "@/components/ui/chart";
import { cn } from "../../classes";
import { SEUIL_COMPACT, formaterValeur } from "../../format";
import {
  CARACTERE_ETIQUETTE,
  CARACTERE_GRADUATION,
  couleurDeSens,
  domaineAvecZero,
  largeurPourLibelles,
  sensAtteinte,
  tronquer,
} from "../../graphiques";
import type { DonneesRealiseObjectif, Polarite } from "../../types";
import { tickCategorieVertical } from "../etiquettes";
import { CadreGraphique, contenuInfobulle, useStatique } from "../rendu";

/** Épaisseur maximale d'une barre (spec 87). */
const EPAISSEUR_MAX = 48;
/** Largeur moyenne d'un caractère du taux d'une ligne seule (24 px) et de sa suite (18 px). */
const CARACTERE_TAUX_SEUL = 14;
const CARACTERE_SUITE_SEULE = 9.6;
/** Écart entre la fin de la barre (ou le repère) et son étiquette. */
const ECART_ETIQUETTE = 12;

interface LigneObjectif {
  categorie: string;
  realise: number | null;
  objectif: number | null;
  atteinte: number | null;
}

/**
 * Un réalisé face à sa cible (spec 57) : une barre horizontale par catégorie pour le réalisé,
 * colorée par le sens (objectif atteint ou non selon la polarité, sinon neutre), un repère
 * vertical net pour l'objectif, et le taux d'atteinte en étiquette, au-delà de la barre et du
 * repère. Une ligne seule devient une barre large, lisible de loin.
 */
export function RealiseObjectif({
  donnees,
  unite,
  decimales,
  polarite,
  largeur,
  hauteur,
}: {
  donnees: DonneesRealiseObjectif;
  unite: string | null;
  /** Spec 86 : décimales décidées par Python ; absentes d'un ancien support. */
  decimales?: number;
  polarite: Polarite | null;
  largeur: number;
  hauteur: number;
}) {
  const statique = useStatique();
  const lignes = useMemo<LigneObjectif[]>(() => {
    const nombre = Math.max(donnees.categories.length, donnees.realise.length);
    return Array.from({ length: nombre }, (_, j) => ({
      categorie: donnees.categories[j] ?? "",
      realise: donnees.realise[j] ?? null,
      objectif: donnees.objectif[j] ?? null,
      atteinte: donnees.atteinte_pct[j] ?? null,
    }));
  }, [donnees]);
  const seule = lignes.length === 1;
  // Une ligne seule n'a pas d'axe : son libellé s'écrit au-dessus de la barre large.
  const sansAxe = seule || donnees.categories.length === 0;
  const largeurAxe = sansAxe ? 0 : Math.min(200, Math.round(largeur * 0.26));
  const bande = hauteur / Math.max(1, lignes.length);
  const epaisseur = seule
    ? Math.max(32, Math.min(EPAISSEUR_MAX, Math.round(hauteur * 0.26)))
    : Math.max(6, Math.min(EPAISSEUR_MAX, Math.round(bande * 0.56)));
  const formater = (v: number | null) =>
    formaterValeur(v, unite, { compactDes: SEUIL_COMPACT, decimales });
  const textes = lignes.map((l) => ({
    taux: formaterValeur(l.atteinte, "%"),
    suite: `${formater(l.realise)} sur ${formater(l.objectif)}`,
  }));
  // L'étiquette s'écrit à droite du tracé : la marge suit la plus longue.
  const margeDroite = seule
    ? Math.ceil(
        Math.max(
          ...textes.map(
            (t) =>
              [...t.taux].length * CARACTERE_TAUX_SEUL +
              [...t.suite].length * CARACTERE_SUITE_SEULE,
          ),
        ) +
          ECART_ETIQUETTE +
          16,
      )
    : largeurPourLibelles(
        textes.map((t) => `${t.taux}   ${t.suite}`),
        CARACTERE_ETIQUETTE,
        ECART_ETIQUETTE + 8,
        40,
        320,
      );
  const domaine = domaineAvecZero(
    lignes.flatMap((l) => [l.realise, l.objectif]),
    0.02,
  );

  return (
    <CadreGraphique largeur={largeur} hauteur={hauteur} config={{ realise: { label: "Réalisé" } }}>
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
            hide={sansAxe}
            width={largeurAxe}
            axisLine={false}
            tickLine={false}
            interval={0}
            tick={tickCategorieVertical(Math.floor((largeurAxe - 12) / CARACTERE_GRADUATION), null)}
          />
          {statique ? null : (
            <ChartTooltip
              isAnimationActive={false}
              cursor={{ fill: "var(--color-canvas-soft-2)" }}
              content={contenuInfobulle((v) => formaterValeur(v, unite))}
            />
          )}
          <Bar
            dataKey="realise"
            name="Réalisé"
            barSize={epaisseur}
            radius={[0, 4, 4, 0]}
            isAnimationActive={false}
          >
            {lignes.map((ligne, j) => (
              <Cell
                key={`${j}-${ligne.categorie}`}
                fill={couleurDeSens(sensAtteinte(ligne.realise, ligne.objectif, polarite))}
              />
            ))}
          </Bar>
          <ReperesEtTaux
            lignes={lignes}
            textes={textes}
            epaisseur={epaisseur}
            bande={bande}
            seule={seule}
          />
        </BarChart>
      )}
    </CadreGraphique>
  );
}

/**
 * Repère de l'objectif (trait vertical qui dépasse la barre) et étiquette du taux d'atteinte,
 * placés par les échelles de Recharts : ils restent là même quand le réalisé manque.
 */
function ReperesEtTaux({
  lignes,
  textes,
  epaisseur,
  bande,
  seule,
}: {
  lignes: readonly LigneObjectif[];
  textes: readonly { taux: string; suite: string }[];
  epaisseur: number;
  bande: number;
  seule: boolean;
}) {
  const x = useXAxisScale();
  const y = useYAxisScale();
  if (!x || !y) return null;
  // Le repère dépasse la barre sans toucher la ligne voisine (20 lignes : bande d'environ 19 px).
  const depasse = seule ? 12 : Math.max(2, Math.min(6, Math.floor((bande - epaisseur) / 2) - 2));
  const serre = !seule && bande < 30;
  return (
    <g>
      {lignes.map((ligne, j) => {
        const centre = y(ligne.categorie, { position: "middle" });
        if (centre === undefined || !Number.isFinite(centre)) return null;
        const xObjectif = ligne.objectif === null ? undefined : x(ligne.objectif);
        const xRealise = ligne.realise === null ? undefined : x(ligne.realise);
        const fins = [xObjectif, xRealise, x(0)].filter(
          (v): v is number => v !== undefined && Number.isFinite(v),
        );
        // Échelles pas encore prêtes (premier rendu) : rien plutôt qu'un texte hors champ.
        if (fins.length === 0) return null;
        const xEtiquette = Math.max(...fins) + ECART_ETIQUETTE;
        const texte = textes[j];
        const xZero = x(0);
        return (
          <g key={`${j}-${ligne.categorie}`}>
            {seule && ligne.categorie && xZero !== undefined ? (
              <text
                x={xZero}
                y={centre - epaisseur / 2 - depasse - 12}
                className="fill-ink text-slide-body"
              >
                <title>{ligne.categorie}</title>
                {tronquer(ligne.categorie, 60)}
              </text>
            ) : null}
            {xObjectif === undefined ? null : (
              <line
                x1={xObjectif}
                x2={xObjectif}
                y1={centre - epaisseur / 2 - depasse}
                y2={centre + epaisseur / 2 + depasse}
                stroke="var(--color-ink)"
                strokeWidth={seule ? 3 : 2}
              />
            )}
            <text
              x={xEtiquette}
              y={centre}
              dy="0.35em"
              className={cn(
                "tabular-nums",
                seule ? "text-slide-body" : serre ? "text-slide-axis" : "text-slide-value",
              )}
            >
              <tspan className={seule ? "fill-ink text-display-md" : "fill-ink font-semibold"}>
                {texte?.taux}
              </tspan>
              <tspan className="fill-body" dx={seule ? 12 : 8}>
                {texte?.suite}
              </tspan>
            </text>
          </g>
        );
      })}
    </g>
  );
}

/** Légende de l'en-tête : le repère de l'objectif, et les deux sens quand la polarité en a. */
export function LegendeRealiseObjectif({ polarite }: { polarite: Polarite | null }) {
  const oriente = polarite === "HIGHER_IS_BETTER" || polarite === "LOWER_IS_BETTER";
  return (
    <ul className="flex min-w-0 shrink justify-end gap-x-4 overflow-hidden text-slide-axis text-body">
      {oriente ? (
        <>
          <li className="flex shrink-0 items-center gap-2">
            <span
              aria-hidden
              className="size-3 shrink-0 rounded-xs"
              style={{ background: couleurDeSens("favorable") }}
            />
            Objectif atteint
          </li>
          <li className="flex shrink-0 items-center gap-2">
            <span
              aria-hidden
              className="size-3 shrink-0 rounded-xs"
              style={{ background: couleurDeSens("defavorable") }}
            />
            Non atteint
          </li>
        </>
      ) : null}
      <li className="flex shrink-0 items-center gap-2">
        <span aria-hidden className="h-3.5 w-0.5 shrink-0 bg-ink" />
        Objectif
      </li>
    </ul>
  );
}
