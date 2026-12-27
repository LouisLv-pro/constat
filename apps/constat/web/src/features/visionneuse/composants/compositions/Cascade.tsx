import { useMemo, type ReactElement } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Rectangle,
  ReferenceLine,
  XAxis,
  YAxis,
  useXAxisScale,
  useYAxisScale,
  DefaultZIndexes,
  ZIndexLayer,
  type BarShapeProps,
} from "recharts";
import { SEUIL_COMPACT, formaterNombre, formaterValeur } from "../../format";
import {
  CARACTERE_ETIQUETTE,
  CARACTERE_GRADUATION,
  couleurSens,
  etendueCascade,
  graduations,
  graduationsCoupees,
  largeurAxeValeurs,
  largeurPourLibelles,
  positionsCascade,
  type BarreCascade,
} from "../../graphiques";
import type { DonneesCascade, Polarite } from "../../types";
import { tickCategorieDeuxLignes, tickCategorieVertical, tickValeur } from "../etiquettes";
import { CadreGraphique, useStatique } from "../rendu";

/** Deux lignes de libellé (`slide-axis`, 16 px, interligne 20) sous la colonne. */
const HAUTEUR_AXE_CATEGORIES = 56;
/** Place au-dessus du tracé pour l'étiquette d'une barre qui atteint la graduation du haut. */
const MARGE_HAUT = 32;
/** Épaisseur maximale d'une barre (spec 87). */
const EPAISSEUR_MAX = 48;
/**
 * En deçà de cette largeur de colonne, la valeur signée (« +402,5 k ») ne tient plus au-dessus
 * de sa barre : la cascade passe en lignes, de haut en bas.
 */
const LARGEUR_COLONNE_MIN = 80;
/** Couleur des deux totaux : neutre, ni la marque ni un sens. */
const COULEUR_TOTAL = "var(--color-body)";
const MENTION_AXE_COUPE = "Axe coupé : les deux totaux ne partent pas de zéro.";
/** Mention (16 px, interligne 20) et son écart avec le tracé, au-dessus d'un axe coupé. */
const HAUTEUR_MENTION = 24;
const ECART_MENTION = 4;

type LigneCascade = BarreCascade & { plage: [number, number] };

/**
 * Du total de départ au total d'arrivée (spec 57) : les deux totaux en barres pleines et neutres
 * depuis zéro, chaque étape flottante entre les deux, colorée par son sens (signe lu à travers la
 * polarité) et étiquetée de sa valeur signée ; un trait fin relie chaque barre à la suivante au
 * niveau où elle s'arrête. Les positions viennent de `positionsCascade`. En colonnes de gauche à
 * droite quand la place le permet, sinon en lignes de haut en bas (12 étapes à demi-largeur).
 */
export function Cascade({
  donnees,
  unite,
  polarite,
  largeur,
  hauteur,
}: {
  donnees: DonneesCascade;
  unite: string | null;
  polarite: Polarite | null;
  largeur: number;
  hauteur: number;
}) {
  const statique = useStatique();
  // Axe coupé : un petit écart devant les totaux ne se lirait pas depuis zéro. Les totaux sont
  // alors dessinés depuis la borne basse (jamais sous elle).
  const { lignes, ticks, coupe } = useMemo(() => {
    const barres = positionsCascade(donnees);
    const etendue = etendueCascade(barres);
    return {
      coupe: etendue.coupe,
      lignes: barres.map<LigneCascade>((b) => ({
        ...b,
        plage: [etendue.coupe ? Math.max(b.bas, etendue.min) : b.bas, b.haut],
      })),
      ticks: etendue.coupe
        ? graduationsCoupees(etendue.min, etendue.max)
        : graduations(
            barres.flatMap((b) => [b.bas, b.haut]),
            5,
            true,
          ),
    };
  }, [donnees]);
  const domaine: [number, number] = [ticks[0] ?? 0, ticks.at(-1) ?? 1];
  const hauteurTrace = coupe ? hauteur - HAUTEUR_MENTION : hauteur;
  const habiller = (trace: ReactElement) =>
    coupe ? (
      <div className="flex flex-col" style={{ width: largeur, height: hauteur }}>
        <p className="h-5 text-slide-axis text-body" style={{ marginBottom: ECART_MENTION }}>
          {MENTION_AXE_COUPE}
        </p>
        {trace}
      </div>
    ) : (
      trace
    );
  const libelles = new Map(lignes.map((l) => [l.cle, l.libelle]));
  const libelleDe = (cle: string) => libelles.get(cle) ?? cle;
  const formaterAxe = (v: number) => formaterNombre(v, { compactDes: 1000 });
  const largeurAxe = largeurAxeValeurs(ticks.map(formaterAxe));
  const colonne = (largeur - largeurAxe) / Math.max(1, lignes.length);
  const horizontale = colonne < LARGEUR_COLONNE_MIN;
  const couleurs = lignes.map((ligne) => (
    <Cell
      key={ligne.cle}
      fill={ligne.total ? COULEUR_TOTAL : couleurSens(ligne.valeur, polarite)}
    />
  ));

  if (horizontale) {
    const bande = hauteurTrace / Math.max(1, lignes.length);
    const epaisseur = Math.max(6, Math.min(28, Math.round(bande * 0.6)));
    const largeurCategories = Math.min(200, Math.round(largeur * 0.3));
    const formater = (v: number | null, signe: boolean) =>
      formaterValeur(v, unite, { compactDes: SEUIL_COMPACT, signe });
    const margeDroite = largeurPourLibelles(
      lignes.map((l) => formater(l.valeur, !l.total)),
      CARACTERE_ETIQUETTE,
      12,
      8,
      180,
    );
    return habiller(
      <CadreGraphique largeur={largeur} hauteur={hauteurTrace} config={{ plage: { label: "" } }}>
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
              dataKey="cle"
              width={largeurCategories}
              axisLine={false}
              tickLine={false}
              interval={0}
              tick={tickCategorieVertical(
                Math.floor((largeurCategories - 12) / CARACTERE_GRADUATION),
                null,
                libelleDe,
              )}
            />
            <ReferenceLine x={coupe ? domaine[0] : 0} stroke="var(--color-mute)" strokeWidth={1} />
            <Bar
              dataKey="plage"
              barSize={epaisseur}
              shape={barreCascade(true)}
              isAnimationActive={false}
            >
              {couleurs}
            </Bar>
            <LiaisonsEtValeurs
              lignes={lignes}
              epaisseur={epaisseur}
              horizontale
              classes={bande < 24 ? CLASSES_SERREES : CLASSES}
              formater={formater}
              base={coupe ? domaine[0] : null}
            />
          </BarChart>
        )}
      </CadreGraphique>,
    );
  }

  const epaisseur = Math.max(8, Math.min(EPAISSEUR_MAX, Math.round(colonne * 0.62)));
  const maxCar = Math.max(4, Math.floor((colonne - 6) / CARACTERE_GRADUATION));
  // Colonnes étroites : étiquettes au corps 16, et l'unité, déjà dans l'en-tête, les quitte.
  const etroite = colonne < 96;
  return habiller(
    <CadreGraphique largeur={largeur} hauteur={hauteurTrace} config={{ plage: { label: "" } }}>
      {(dimensions) => (
        <BarChart
          {...dimensions}
          data={lignes}
          margin={{ top: MARGE_HAUT, right: 0, bottom: 0, left: 0 }}
          accessibilityLayer={!statique}
        >
          <CartesianGrid vertical={false} stroke="var(--color-hairline)" />
          <XAxis
            dataKey="cle"
            axisLine={false}
            tickLine={false}
            interval={0}
            height={HAUTEUR_AXE_CATEGORIES}
            tick={tickCategorieDeuxLignes(maxCar, libelleDe)}
          />
          <YAxis
            width={largeurAxe}
            axisLine={false}
            tickLine={false}
            ticks={ticks}
            domain={domaine}
            tick={tickValeur(formaterAxe)}
          />
          <Bar
            dataKey="plage"
            barSize={epaisseur}
            shape={barreCascade(false)}
            isAnimationActive={false}
          >
            {couleurs}
          </Bar>
          <LiaisonsEtValeurs
            lignes={lignes}
            epaisseur={epaisseur}
            horizontale={false}
            classes={etroite ? CLASSES_SERREES : CLASSES}
            formater={(v, signe) =>
              formaterValeur(v, etroite ? null : unite, { compactDes: SEUIL_COMPACT, signe })
            }
            base={coupe ? domaine[0] : null}
            largeurAxe={largeurAxe}
          />
        </BarChart>
      )}
    </CadreGraphique>,
  );
}

/** Classes des valeurs : un total en gras à l'encre, une étape au ton du corps. */
const CLASSES = {
  total: "fill-ink text-slide-value font-semibold tabular-nums",
  etape: "fill-body text-slide-value tabular-nums",
};
const CLASSES_SERREES = {
  total: "fill-ink text-slide-axis font-semibold tabular-nums",
  etape: "fill-body text-slide-axis tabular-nums",
};

/**
 * Barre d'une cascade : un total est arrondi du côté opposé à zéro (son pied reste carré, posé
 * sur l'axe), une étape flottante aux deux bouts ; une étape nulle reste visible (2 px).
 */
function barreCascade(horizontale: boolean) {
  return function Barre(props: BarShapeProps): ReactElement {
    const brut = {
      x: Number(props.x ?? 0),
      y: Number(props.y ?? 0),
      l: Number(props.width ?? 0),
      h: Number(props.height ?? 0),
    };
    const x = Math.min(brut.x, brut.x + brut.l);
    const y = Math.min(brut.y, brut.y + brut.h);
    const largeur = Math.abs(brut.l);
    const hauteur = Math.abs(brut.h);
    const longueur = horizontale ? largeur : hauteur;
    if (longueur < 2) {
      return horizontale ? (
        <rect x={x + largeur / 2 - 1} y={y} width={2} height={hauteur} fill={props.fill} />
      ) : (
        <rect x={x} y={y + hauteur / 2 - 1} width={largeur} height={2} fill={props.fill} />
      );
    }
    const ligne = props.payload as LigneCascade | undefined;
    const r = longueur >= 8 ? 4 : 0;
    const negatif = (ligne?.valeur ?? 0) < 0;
    // Coins dans l'ordre de Recharts : haut gauche, haut droit, bas droit, bas gauche.
    const rayon: [number, number, number, number] = !ligne?.total
      ? [r, r, r, r]
      : horizontale
        ? negatif
          ? [r, 0, 0, r]
          : [0, r, r, 0]
        : negatif
          ? [0, 0, r, r]
          : [r, r, 0, 0];
    return <Rectangle {...props} x={x} y={y} width={largeur} height={hauteur} radius={rayon} />;
  };
}

/**
 * Traits de liaison et valeurs des barres, placés par les échelles de Recharts. En colonnes : la
 * valeur au-dessus d'une barre qui monte, au-dessous d'une barre qui descend. En lignes : à
 * droite d'une barre qui monte, à gauche d'une barre qui descend.
 */
function LiaisonsEtValeurs({
  lignes,
  epaisseur,
  horizontale,
  classes,
  formater,
  base,
  largeurAxe,
}: {
  lignes: readonly LigneCascade[];
  epaisseur: number;
  horizontale: boolean;
  classes: { total: string; etape: string };
  formater: (valeur: number | null, signe: boolean) => string;
  /** Borne basse d'un axe coupé (marques de coupure) ; `null` : l'axe part de zéro. */
  base: number | null;
  /** Largeur de l'axe des valeurs (colonnes) : la marque d'axe est posée à son bord droit. */
  largeurAxe?: number;
}) {
  const echelleX = useXAxisScale();
  const echelleY = useYAxisScale();
  if (!echelleX || !echelleY) return null;
  const categorie = (cle: string) => {
    const v = (horizontale ? echelleY : echelleX)(cle, { position: "middle" });
    return v !== undefined && Number.isFinite(v) ? v : undefined;
  };
  const niveau = (valeur: number) => {
    const v = (horizontale ? echelleX : echelleY)(valeur);
    return v !== undefined && Number.isFinite(v) ? v : undefined;
  };
  const demi = epaisseur / 2;
  const pied = base === null ? undefined : niveau(base);
  return (
    <g>
      {lignes.map((ligne, i) => {
        const suivante = lignes[i + 1];
        const debut = categorie(ligne.cle);
        const fin = suivante ? categorie(suivante.cle) : undefined;
        const v = niveau(ligne.fin);
        if (debut === undefined || fin === undefined || v === undefined) return null;
        const [a, b] = [debut + demi, fin - demi];
        return (
          <line
            key={`liaison-${ligne.cle}`}
            x1={horizontale ? v : a}
            x2={horizontale ? v : b}
            y1={horizontale ? a : v}
            y2={horizontale ? b : v}
            stroke="var(--color-mute)"
            strokeWidth={1}
          />
        );
      })}
      {lignes.map((ligne) => {
        const centre = categorie(ligne.cle);
        const recule = (ligne.valeur ?? 0) < 0;
        const bord = niveau(recule ? ligne.bas : ligne.haut);
        if (centre === undefined || bord === undefined) return null;
        const texte = formater(ligne.valeur, !ligne.total);
        const classe = ligne.total ? classes.total : classes.etape;
        return horizontale ? (
          <text
            key={`valeur-${ligne.cle}`}
            x={recule ? bord - 8 : bord + 8}
            y={centre}
            dy="0.35em"
            textAnchor={recule ? "end" : "start"}
            className={classe}
          >
            {texte}
          </text>
        ) : (
          <text
            key={`valeur-${ligne.cle}`}
            x={centre}
            y={recule ? bord + 8 : bord - 8}
            dy={recule ? "0.71em" : 0}
            textAnchor="middle"
            className={classe}
          >
            {texte}
          </text>
        );
      })}
      {pied === undefined ? null : (
        // Au-dessus des barres (couche de Recharts), sans quoi les coupures disparaissent.
        <ZIndexLayer zIndex={DefaultZIndexes.bar + 1}>
          <g aria-hidden="true">
            {lignes
              .filter((ligne) => ligne.total)
              .map((ligne) => {
                const centre = categorie(ligne.cle);
                if (centre === undefined) return null;
                const [a, b] = [centre - demi - 3, centre + demi + 3];
                return COUPURES.map((decalage) => (
                  <line
                    key={`coupure-${ligne.cle}-${decalage}`}
                    {...(horizontale
                      ? { x1: pied + decalage + 3, x2: pied + decalage - 3, y1: a, y2: b }
                      : { x1: a, x2: b, y1: pied - decalage + 3, y2: pied - decalage - 3 })}
                    stroke="var(--color-canvas)"
                    strokeWidth={2.5}
                  />
                ));
              })}
            {COUPURES.map((decalage) => {
              // Sur l'axe des valeurs (colonnes) ; en lignes, sur le trait de base, à mi-hauteur.
              const milieu = horizontale
                ? categorie(lignes[Math.floor(lignes.length / 2)]?.cle ?? "")
                : 0;
              if (milieu === undefined) return null;
              return (
                <line
                  key={`coupure-axe-${decalage}`}
                  {...(horizontale
                    ? {
                        x1: pied + decalage + 4,
                        x2: pied + decalage - 4,
                        y1: milieu - 5,
                        y2: milieu + 5,
                      }
                    : {
                        x1: (largeurAxe ?? 0) - 4,
                        x2: (largeurAxe ?? 0) + 4,
                        y1: pied - decalage + 3,
                        y2: pied - decalage - 3,
                      })}
                  stroke="var(--color-mute)"
                  strokeWidth={1}
                />
              );
            })}
          </g>
        </ZIndexLayer>
      )}
    </g>
  );
}

/** Décalages (px) des deux traits obliques d'une marque de coupure. */
const COUPURES = [2, 7];
