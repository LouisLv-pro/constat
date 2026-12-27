import {
  SEUIL_COMPACT,
  decimalesDe,
  formaterValeur,
  libelleCategorie,
  uniteDe,
} from "../../format";
import { CARACTERE_GRADUATION, couleurChaleur, intensiteChaleur } from "../../graphiques";
import type { DonneesCarteChaleur, Encodage } from "../../types";

/** Libellés de ligne (`slide-axis`, 16 px) coupés à `CARACTERES_LIGNE` caractères. */
const LARGEUR_LIBELLES = 200;
const CARACTERES_LIGNE = 20;
const HAUTEUR_ENTETE = 40;
const HAUTEUR_LEGENDE = 36;
const HAUTEUR_MAX_CASE = 48;
/** Une case plus petite que ça n'écrit pas sa valeur (`slide-value`, 18 px). */
const LARGEUR_MIN_VALEUR = 72;
const HAUTEUR_MIN_VALEUR = 24;
const ECHELON = 5;

function coupe(texte: string, max: number): string {
  return texte.length > max ? `${texte.slice(0, max - 1)}…` : texte;
}

/**
 * `carte_chaleur` (spec 77) : deux dimensions croisées, une case par valeur. La couleur suit la
 * place de la valeur entre `min` et `max` (calculés par Python) : séquentielle, ou divergente
 * autour de zéro quand la mesure change de signe. Une case absente reste vide (jamais zéro).
 */
export function CarteChaleur({
  donnees,
  encodage,
  largeur,
  hauteur,
  hauteurCaseMax = HAUTEUR_MAX_CASE,
}: {
  donnees: DonneesCarteChaleur;
  encodage: Encodage;
  largeur: number;
  hauteur: number;
  hauteurCaseMax?: number;
}) {
  const unite = uniteDe(encodage, 0);
  const { lignes, colonnes, valeurs } = donnees;
  const min = donnees.min ?? 0;
  const max = donnees.max ?? 0;
  const largeurCase = (largeur - LARGEUR_LIBELLES) / Math.max(1, colonnes.length);
  const hauteurCase = Math.min(
    hauteurCaseMax,
    (hauteur - HAUTEUR_ENTETE - HAUTEUR_LEGENDE) / Math.max(1, lignes.length),
  );
  const afficheValeur = largeurCase >= LARGEUR_MIN_VALEUR && hauteurCase >= HAUTEUR_MIN_VALEUR;
  const decimales = decimalesDe(encodage, 0);
  const formater = (v: number | null) =>
    formaterValeur(v, unite, { compactDes: SEUIL_COMPACT, decimales });
  const echelons = Array.from(
    { length: ECHELON },
    (_, k) => min + ((max - min) * k) / (ECHELON - 1),
  );
  const yLegende = HAUTEUR_ENTETE + lignes.length * hauteurCase + 12;

  return (
    <svg
      width={largeur}
      height={hauteur}
      role="img"
      aria-label={`Carte de chaleur, ${lignes.length} lignes, ${colonnes.length} colonnes`}
    >
      {colonnes.map((colonne, j) => (
        <text
          key={`${j}-${colonne}`}
          x={LARGEUR_LIBELLES + (j + 0.5) * largeurCase}
          y={HAUTEUR_ENTETE - 10}
          textAnchor="middle"
          className="fill-body text-slide-axis"
        >
          <title>{colonne}</title>
          {coupe(
            libelleCategorie(colonne),
            Math.max(4, Math.floor((largeurCase - 8) / CARACTERE_GRADUATION)),
          )}
        </text>
      ))}
      {lignes.map((ligne, i) => (
        <g key={`${i}-${ligne}`}>
          <text
            x={LARGEUR_LIBELLES - 12}
            y={HAUTEUR_ENTETE + (i + 0.5) * hauteurCase}
            dy="0.35em"
            textAnchor="end"
            className="fill-body text-slide-axis"
          >
            <title>{ligne}</title>
            {coupe(libelleCategorie(ligne), CARACTERES_LIGNE)}
          </text>
          {colonnes.map((colonne, j) => {
            const valeur = valeurs[i]?.[j] ?? null;
            const x = LARGEUR_LIBELLES + j * largeurCase;
            const y = HAUTEUR_ENTETE + i * hauteurCase;
            if (valeur === null) {
              return (
                <rect
                  key={`${i}-${j}`}
                  x={x + 1}
                  y={y + 1}
                  width={largeurCase - 2}
                  height={hauteurCase - 2}
                  rx={2}
                  fill="none"
                  stroke="var(--color-hairline)"
                />
              );
            }
            const couleur = couleurChaleur(valeur, min, max);
            const forte = intensiteChaleur(valeur, min, max) > 0.6;
            return (
              <g key={`${i}-${j}`}>
                <rect
                  x={x + 1}
                  y={y + 1}
                  width={largeurCase - 2}
                  height={hauteurCase - 2}
                  rx={2}
                  fill={couleur}
                >
                  <title>{`${ligne}, ${colonne} : ${formater(valeur)}`}</title>
                </rect>
                {afficheValeur ? (
                  <text
                    x={x + largeurCase / 2}
                    y={y + hauteurCase / 2}
                    dy="0.35em"
                    textAnchor="middle"
                    className={`text-slide-value tabular-nums ${forte ? "fill-canvas" : "fill-ink"}`}
                  >
                    {formaterValeur(valeur, null, { compactDes: SEUIL_COMPACT })}
                  </text>
                ) : null}
              </g>
            );
          })}
        </g>
      ))}
      {donnees.min !== null && donnees.max !== null
        ? echelons.map((valeur, k) => (
            <g key={k}>
              <rect
                x={LARGEUR_LIBELLES + k * 28}
                y={yLegende}
                width={24}
                height={12}
                rx={2}
                fill={couleurChaleur(valeur, min, max)}
              />
            </g>
          ))
        : null}
      {donnees.min !== null && donnees.max !== null ? (
        <text
          x={LARGEUR_LIBELLES + ECHELON * 28 + 8}
          y={yLegende + 6}
          dy="0.35em"
          className="fill-body text-slide-axis tabular-nums"
        >
          {`${formater(min)} à ${formater(max)}`}
        </text>
      ) : null}
    </svg>
  );
}
