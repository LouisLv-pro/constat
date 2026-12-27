import {
  SEUIL_COMPACT,
  decimalesDe,
  formaterValeur,
  libelleCategorie,
  uniteDe,
} from "../../format";
import {
  couleurCategorie,
  couleurSerie,
  ecarterEtiquettes,
  miseEnAvantPresente,
} from "../../graphiques";
import type { DonneesPente, Encodage } from "../../types";

const MARGE_HAUT = 40;
const MARGE_BAS = 12;
/**
 * Place des étiquettes (nom en `slide-axis` et valeur en `slide-value` à gauche, valeur à
 * droite) de part et d'autre des axes.
 */
const MARGE_GAUCHE = 280;
const MARGE_DROITE = 120;
const ECART_ETIQUETTES = 22;
const RAYON = 4;

/**
 * `pente` (spec 77) : deux périodes face à face, une ligne par catégorie de la première à la
 * seconde. Le nom et la valeur de départ sont à gauche, la valeur d'arrivée à droite. L'échelle
 * suit les valeurs (pas de zéro imposé) ; la catégorie citée garde sa couleur, les autres passent
 * au ton neutre.
 */
export function Pente({
  donnees,
  encodage,
  miseEnAvant,
  largeur,
  hauteur,
}: {
  donnees: DonneesPente;
  encodage: Encodage;
  miseEnAvant: string | null;
  largeur: number;
  hauteur: number;
}) {
  const unite = uniteDe(encodage, 0);
  const cite = miseEnAvantPresente(
    donnees.lignes.map((l) => l.categorie),
    miseEnAvant,
  );
  const valeurs = donnees.lignes
    .flatMap((l) => [l.debut, l.fin])
    .filter((v): v is number => v !== null);
  const min = Math.min(...valeurs);
  const max = Math.max(...valeurs);
  const haut = MARGE_HAUT;
  const bas = hauteur - MARGE_BAS;
  const y = (v: number) => haut + ((max - v) / (max - min || 1)) * (bas - haut);
  const gauche = MARGE_GAUCHE;
  const droite = largeur - MARGE_DROITE;
  const decimales = decimalesDe(encodage, 0);
  const formater = (v: number | null) =>
    formaterValeur(v, unite, { compactDes: SEUIL_COMPACT, decimales });
  const ecarts = (cle: "debut" | "fin") =>
    ecarterEtiquettes(
      donnees.lignes.map((l) => (l[cle] === null ? bas : y(l[cle]))),
      ECART_ETIQUETTES,
      haut,
      bas,
    );
  const etiquettesDebut = ecarts("debut");
  const etiquettesFin = ecarts("fin");
  const debut = donnees.debut ?? "";
  const fin = donnees.fin ?? "";

  return (
    <svg width={largeur} height={hauteur} role="img" aria-label={`Pente de ${debut} à ${fin}`}>
      <text x={gauche} y={16} textAnchor="middle" className="fill-body text-slide-axis">
        <title>{debut}</title>
        {libelleCategorie(debut)}
      </text>
      <text x={droite} y={16} textAnchor="middle" className="fill-body text-slide-axis">
        <title>{fin}</title>
        {libelleCategorie(fin)}
      </text>
      <line x1={gauche} x2={gauche} y1={haut} y2={bas} stroke="var(--color-hairline)" />
      <line x1={droite} x2={droite} y1={haut} y2={bas} stroke="var(--color-hairline)" />
      {donnees.lignes.map((ligne, i) => {
        const couleur = couleurCategorie(ligne.categorie, cite, couleurSerie(0));
        const trace = ligne.debut !== null && ligne.fin !== null;
        return (
          <g key={`${i}-${ligne.categorie}`}>
            <title>{`${ligne.categorie} : ${formater(ligne.debut)} → ${formater(ligne.fin)}`}</title>
            {trace ? (
              <line
                x1={gauche}
                x2={droite}
                y1={y(ligne.debut ?? 0)}
                y2={y(ligne.fin ?? 0)}
                stroke={couleur}
                strokeWidth={2}
              />
            ) : null}
            {ligne.debut !== null ? (
              <circle cx={gauche} cy={y(ligne.debut)} r={RAYON} fill={couleur} />
            ) : null}
            {ligne.fin !== null ? (
              <circle cx={droite} cy={y(ligne.fin)} r={RAYON} fill={couleur} />
            ) : null}
            <text
              x={gauche - 12}
              y={etiquettesDebut[i]}
              dy="0.35em"
              textAnchor="end"
              className="fill-ink text-slide-axis"
            >
              {`${ligne.categorie} `}
              <tspan className="text-slide-value tabular-nums">{formater(ligne.debut)}</tspan>
            </text>
            <text
              x={droite + 12}
              y={etiquettesFin[i]}
              dy="0.35em"
              className="fill-ink text-slide-value tabular-nums"
            >
              {formater(ligne.fin)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
