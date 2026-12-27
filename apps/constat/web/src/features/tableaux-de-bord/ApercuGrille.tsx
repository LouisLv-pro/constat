// Spec 112 : l'aperçu d'une mise en page, dessiné depuis les places reçues de l'agent. Une forme par
// rôle, la même partout : ce n'est pas un graphique, aucune donnée n'y est.

import { memo } from "react";
import type { GrilleTableau, PlaceVignette, RoleVignette } from "@/lib/projets";
import { decrireGrille } from "./trames";

/** Le cadre, en unités du dessin : douze colonnes, et la hauteur de sept lignes (la plupart). */
const LARGEUR = 160;
const HAUTEUR = 100;
const COLONNES = 12;
const LIGNES = 7;
const ECART = 3;
const MARGE = 3;

interface Cadre {
  x: number;
  y: number;
  largeur: number;
  hauteur: number;
}

/** Une grille plus haute que le cadre se tasse ; une plus basse laisse le bas vide. */
function hauteurDeLigne(places: readonly PlaceVignette[]): number {
  const lignes = Math.max(LIGNES, ...places.map((p) => p.ligne + p.hauteur - 1));
  return HAUTEUR / lignes;
}

const arrondi = (n: number) => Math.round(n * 10) / 10;

function cadreDe({ colonne, ligne, largeur, hauteur }: PlaceVignette, parLigne: number): Cadre {
  const parColonne = LARGEUR / COLONNES;
  return {
    x: arrondi((colonne - 1) * parColonne + ECART / 2),
    y: arrondi((ligne - 1) * parLigne + ECART / 2),
    largeur: arrondi(largeur * parColonne - ECART),
    hauteur: arrondi(hauteur * parLigne - ECART),
  };
}

interface Props {
  grille: GrilleTableau;
  /** Décorative à côté d'un nom qui dit déjà tout ; sinon l'aperçu se décrit. */
  decorative?: boolean;
  className?: string;
}

export const ApercuGrille = memo(function ApercuGrille({
  grille,
  decorative = false,
  className,
}: Props) {
  const parLigne = hauteurDeLigne(grille.places);
  return (
    <svg
      viewBox={`0 0 ${LARGEUR} ${HAUTEUR}`}
      // Un tableau de bord commence en haut de son cadre.
      preserveAspectRatio="xMidYMin meet"
      className={className}
      {...(decorative
        ? { "aria-hidden": true }
        : { role: "img", "aria-label": `Mise en page : ${decrireGrille(grille)}` })}
    >
      {grille.places.map((place) => {
        const cadre = cadreDe(place, parLigne);
        return (
          <g key={`${place.colonne}-${place.ligne}`}>
            <rect
              x={cadre.x}
              y={cadre.y}
              width={cadre.largeur}
              height={cadre.hauteur}
              rx={1.5}
              vectorEffect="non-scaling-stroke"
              className="fill-canvas stroke-hairline"
            />
            <Forme role={place.role} cadre={cadre} />
          </g>
        );
      })}
    </svg>
  );
});

/** Ce que la vignette montre, en gris du thème. */
function Forme({ role, cadre }: { role: RoleVignette; cadre: Cadre }) {
  const x = cadre.x + MARGE;
  const y = cadre.y + MARGE;
  const largeur = cadre.largeur - 2 * MARGE;
  const hauteur = cadre.hauteur - 2 * MARGE;
  switch (role) {
    case "chiffre":
      // Un nombre : court et plein, centré dans sa rangée.
      return (
        <rect
          x={x}
          y={arrondi(cadre.y + cadre.hauteur / 2 - 2.5)}
          width={Math.min(18, arrondi(largeur * 0.6))}
          height={5}
          rx={1}
          className="fill-mute"
        />
      );
    case "evolution":
      return (
        <>
          <path
            d={`M${x} ${arrondi(y + hauteur)}h${arrondi(largeur)}`}
            vectorEffect="non-scaling-stroke"
            className="stroke-hairline"
          />
          <polyline
            points={COURBE.map(
              ([a, b]) => `${arrondi(x + a * largeur)},${arrondi(y + b * hauteur)}`,
            ).join(" ")}
            strokeWidth={1.5}
            strokeLinecap="round"
            strokeLinejoin="round"
            className="fill-none stroke-mute"
          />
        </>
      );
    case "comparaison": {
      const nombre = Math.min(8, Math.max(4, Math.round(largeur / 11)));
      const pas = largeur / nombre;
      return Array.from({ length: nombre }, (_, i) => {
        const h = arrondi(hauteur * (1 - (0.7 * i) / (nombre - 1)));
        return (
          <rect
            key={i}
            x={arrondi(x + i * pas + pas * 0.15)}
            y={arrondi(y + hauteur - h)}
            width={arrondi(pas * 0.7)}
            height={h}
            rx={0.8}
            className="fill-hairline-strong/70"
          />
        );
      });
    }
    case "detail": {
      const nombre = Math.max(2, Math.floor(hauteur / 5));
      return Array.from({ length: nombre }, (_, i) => (
        <rect
          key={i}
          x={x}
          y={arrondi(y + (i * hauteur) / nombre)}
          width={arrondi(largeur)}
          height={i === 0 ? 2.5 : 1.5}
          rx={0.7}
          className={i === 0 ? "fill-hairline-strong" : "fill-hairline"}
        />
      ));
    }
  }
}

const COURBE = [
  [0, 0.75],
  [0.2, 0.55],
  [0.4, 0.62],
  [0.6, 0.3],
  [0.8, 0.4],
  [1, 0.08],
] as const;
