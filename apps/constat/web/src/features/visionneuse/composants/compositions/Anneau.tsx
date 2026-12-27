import { formaterValeur, uniteDe } from "../../format";
import {
  COULEUR_ATTENUEE,
  couleurCategorie,
  couleurSerie,
  miseEnAvantPresente,
} from "../../graphiques";
import type { DonneesAnneau, Encodage } from "../../types";

/** Rayon intérieur de l'anneau, en part du rayon extérieur. */
const RAYON_INTERIEUR = 0.58;
const CENTRE = 100;
const RAYON = 96;

function estAutres(categorie: string): boolean {
  return categorie.trim().toLocaleLowerCase("fr") === "autres";
}

function couleurSecteur(categorie: string, rang: number): string {
  if (estAutres(categorie)) return COULEUR_ATTENUEE;
  return couleurSerie(rang);
}

function point(rayon: number, angle: number): [number, number] {
  return [CENTRE + rayon * Math.cos(angle), CENTRE + rayon * Math.sin(angle)];
}

/** Tracé d'un secteur d'anneau, de `debut` à `fin` (radians), dans le sens horaire. */
function secteur(debut: number, fin: number): string {
  const exterieur = RAYON;
  const interieur = RAYON * RAYON_INTERIEUR;
  const [x0, y0] = point(exterieur, debut);
  const [x1, y1] = point(exterieur, fin);
  const [x2, y2] = point(interieur, fin);
  const [x3, y3] = point(interieur, debut);
  const grand = fin - debut > Math.PI ? 1 : 0;
  return [
    `M${x0.toFixed(2)},${y0.toFixed(2)}`,
    `A${exterieur},${exterieur} 0 ${grand} 1 ${x1.toFixed(2)},${y1.toFixed(2)}`,
    `L${x2.toFixed(2)},${y2.toFixed(2)}`,
    `A${interieur},${interieur} 0 ${grand} 0 ${x3.toFixed(2)},${y3.toFixed(2)}`,
    "Z",
  ].join(" ");
}

/**
 * `anneau` (spec 76) : une part du total par secteur, la cinquième couleur de la palette au plus
 * et « Autres » en `series-muted`. Les parts viennent de Python (`parts_pct`), le web ne calcule
 * ni total ni regroupement. La part citée (`miseEnAvant`) garde sa couleur, les autres passent au
 * ton neutre, comme les barres. `onCategorie` (édition, spec 89) : un clic sur une part remonte
 * sa catégorie.
 */
export function Anneau({
  donnees,
  encodage,
  miseEnAvant = null,
  largeur,
  hauteur,
  legende = 0,
  onCategorie,
}: {
  donnees: DonneesAnneau;
  encodage: Encodage;
  miseEnAvant?: string | null;
  largeur: number;
  hauteur: number;
  /** Spec 112 : largeur gardée à la légende, écart compris ; l'anneau rétrécit pour elle. */
  legende?: number;
  onCategorie?: (categorie: string) => void;
}) {
  const serie = donnees.series[0];
  const nom = serie?.nom ?? "";
  const unite = uniteDe(encodage, 0, nom);
  const parts = donnees.parts_pct;
  const cite = miseEnAvantPresente(donnees.categories, miseEnAvant);
  const total = parts.reduce((somme, part) => somme + Math.max(0, part), 0);
  const secteurs = donnees.categories.map((categorie, i) => {
    const part = Math.max(0, parts[i] ?? 0);
    const avant = parts.slice(0, i).reduce((somme, valeur) => somme + Math.max(0, valeur), 0);
    const debut = -Math.PI / 2 + (total > 0 ? (avant / total) * Math.PI * 2 : 0);
    const fin = debut + (total > 0 ? (part / total) * Math.PI * 2 : 0);
    const rang = donnees.categories.slice(0, i).filter((nom) => !estAutres(nom)).length;
    return {
      categorie,
      trace: secteur(debut, fin),
      couleur: couleurCategorie(categorie, cite, couleurSecteur(categorie, rang)),
      valeur: serie?.valeurs[i] ?? null,
      part,
    };
  });
  const taille = Math.max(120, Math.min(largeur * 0.48, hauteur, largeur - legende));
  return (
    <div className="flex h-full items-center gap-8">
      <svg
        viewBox="0 0 200 200"
        width={taille}
        height={taille}
        role="img"
        aria-label={`Anneau ${nom}`.trim()}
        className="shrink-0"
      >
        {secteurs.map((s) => (
          <path
            key={s.categorie}
            d={s.trace}
            fill={s.couleur}
            className={onCategorie ? "cursor-pointer" : undefined}
            onClick={onCategorie ? () => onCategorie(s.categorie) : undefined}
          />
        ))}
      </svg>
      <ul className="flex min-w-0 flex-col gap-3 text-slide-axis text-body">
        {secteurs.map((s) => (
          <li key={s.categorie} className="flex min-w-0 items-center gap-2">
            <span
              aria-hidden
              className="size-3 shrink-0 rounded-xs"
              style={{ background: s.couleur }}
            />
            <span className="min-w-0 truncate" title={s.categorie}>
              {s.categorie}
            </span>
            <span className="ml-auto shrink-0 pl-4 text-slide-value text-ink tabular-nums">
              {formaterValeur(s.valeur, unite)}
            </span>
            <span className="w-20 shrink-0 text-right text-body tabular-nums">
              {formaterValeur(s.part, "%")}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
