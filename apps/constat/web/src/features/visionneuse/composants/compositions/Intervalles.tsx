import { SEUIL_COMPACT, formaterNombre } from "../../format";
import { CARACTERE_GRADUATION, couleurSerie, graduations, tronquer } from "../../graphiques";
import type { DonneesIntervalles, Echelle, Encodage } from "../../types";

/** L'étiquette du repère au-dessus, les graduations en `slide-axis` (16 px) en dessous. */
const MARGE_HAUT = 28;
const MARGE_BAS = 32;
const ECART = 16;
const RAYON = 5;
/** Demi-hauteur du trait qui ferme une borne. */
const BUTEE = 5;
/** Part de la largeur que les libellés de catégorie peuvent prendre, au plus. */
const PART_LIBELLES = 0.38;

type Ligne = DonneesIntervalles["lignes"][number];

/**
 * `intervalles` (spec 113) : un point par catégorie et une barre de sa borne basse à sa borne
 * haute, les trois valeurs écrites à droite. Le repère (1 pour un rapport, 0 pour un écart, un
 * seuil) est une ligne verticale pointillée : un intervalle qui la touche se voit d'un coup d'œil.
 */
export function Intervalles({
  donnees,
  encodage,
  largeur,
  hauteur,
  echelle = null,
}: {
  donnees: DonneesIntervalles;
  encodage: Encodage;
  largeur: number;
  hauteur: number;
  /** Bornes communes d'une comparaison, décidées par Python. */
  echelle?: Echelle | null;
}) {
  const { lignes, repere } = donnees;
  const estimation = encodage.valeurs[0] ?? "";
  const colonnes = [estimation, ...(encodage.bornes?.[estimation] ?? [])];
  // Les trois nombres d'une ligne se comparent : mêmes décimales partout. Si Python n'en a pas pour
  // l'une (des valeurs trop petites), chacune garde ses chiffres significatifs, jamais un faux 0.
  const connues = colonnes.flatMap((c) => encodage.decimales?.[c] ?? []);
  const decimales = connues.length === colonnes.length ? Math.max(...connues) : undefined;
  const ecrire = (v: number | null) => formaterNombre(v, { decimales, compactDes: SEUIL_COMPACT });
  const textes = lignes.map((l) =>
    l.bas === null || l.haut === null
      ? ecrire(l.valeur)
      : `${ecrire(l.valeur)} [${ecrire(l.bas)} ; ${ecrire(l.haut)}]`,
  );

  const plusLong = (mots: string[]) =>
    Math.max(0, ...mots.map((m) => m.length)) * CARACTERE_GRADUATION;
  const largeurLibelles = Math.min(
    largeur * PART_LIBELLES,
    plusLong(lignes.map((l) => l.categorie)),
  );
  const maxCar = Math.max(4, Math.floor(largeurLibelles / CARACTERE_GRADUATION));
  const gauche = largeurLibelles + ECART;
  const droite = Math.max(gauche + 1, largeur - plusLong(textes) - ECART);
  const bas = hauteur - MARGE_BAS;
  const pas = (bas - MARGE_HAUT) / Math.max(1, lignes.length);

  const commune =
    typeof echelle?.min === "number" && typeof echelle.max === "number" && echelle.max > echelle.min
      ? ([echelle.min, echelle.max] as const)
      : null;
  const rondes = graduations(
    commune ?? [...lignes.flatMap((l) => [l.valeur, l.bas, l.haut]), repere?.valeur ?? null],
    5,
  );
  const ticks = commune ? rondes.filter((v) => v >= commune[0] && v <= commune[1]) : rondes;
  const [x0, x1] = commune ?? [ticks[0] ?? 0, ticks.at(-1) ?? 1];
  const x = (v: number) => gauche + ((v - x0) / (x1 - x0 || 1)) * (droite - gauche);

  return (
    <svg
      width={largeur}
      height={hauteur}
      role="img"
      aria-label={`Intervalles : ${encodage.libelles?.[estimation] ?? estimation}, ${lignes.length} lignes`}
    >
      {ticks.map((v) => (
        <g key={v}>
          <line x1={x(v)} x2={x(v)} y1={MARGE_HAUT} y2={bas} stroke="var(--color-hairline)" />
          <text
            x={x(v)}
            y={bas + 8}
            dy="0.71em"
            textAnchor="middle"
            className="fill-body text-slide-axis tabular-nums"
          >
            {formaterNombre(v, { compactDes: 1000 })}
          </text>
        </g>
      ))}
      {repere ? (
        <g data-repere>
          <line
            x1={x(repere.valeur)}
            x2={x(repere.valeur)}
            y1={MARGE_HAUT - 4}
            y2={bas}
            stroke="var(--color-mute)"
            strokeDasharray="4 4"
          />
          <text
            x={x(repere.valeur)}
            y={16}
            textAnchor="middle"
            className="fill-body text-slide-axis"
          >
            {`${repere.libelle} (${formaterNombre(repere.valeur)})`}
          </text>
        </g>
      ) : null}
      {lignes.map((ligne, i) => (
        <LigneIntervalle
          key={`${i}-${ligne.categorie}`}
          ligne={ligne}
          libelle={tronquer(ligne.categorie, maxCar)}
          texte={textes[i] ?? ""}
          x={x}
          y={MARGE_HAUT + pas * (i + 0.5)}
          finLibelle={largeurLibelles}
          largeur={largeur}
        />
      ))}
    </svg>
  );
}

function LigneIntervalle({
  ligne,
  libelle,
  texte,
  x,
  y,
  finLibelle,
  largeur,
}: {
  ligne: Ligne;
  libelle: string;
  texte: string;
  x: (valeur: number) => number;
  y: number;
  finLibelle: number;
  largeur: number;
}) {
  const { valeur, bas, haut } = ligne;
  const couleur = couleurSerie(0);
  return (
    <g data-ligne>
      <title>{`${ligne.categorie} : ${texte}`}</title>
      <text x={finLibelle} y={y} dy="0.35em" textAnchor="end" className="fill-body text-slide-axis">
        {libelle}
      </text>
      {bas !== null && haut !== null ? (
        <path
          data-intervalle
          d={`M${x(bas)},${y}H${x(haut)}M${x(bas)},${y - BUTEE}v${2 * BUTEE}M${x(haut)},${y - BUTEE}v${2 * BUTEE}`}
          stroke={couleur}
          strokeWidth={2}
          fill="none"
        />
      ) : null}
      {valeur !== null ? (
        <circle
          cx={x(valeur)}
          cy={y}
          r={RAYON}
          fill={couleur}
          stroke="var(--color-canvas)"
          strokeWidth={1.5}
        />
      ) : null}
      <text
        x={largeur}
        y={y}
        dy="0.35em"
        textAnchor="end"
        className="fill-ink text-slide-axis tabular-nums"
      >
        {texte}
      </text>
    </g>
  );
}
