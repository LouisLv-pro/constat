// Un graphique du moteur dessiné hors d'un support : dans la conversation (spec 109) et dans un
// tableau de bord (spec 112). Thème de l'app, échelle fixe, jamais la marque du projet.

import {
  Component,
  useLayoutEffect,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react";
import { Graphique } from "@/features/visionneuse/composants/Graphique";
import { variablesDeMarque } from "@/features/visionneuse/theme";
import type { Graphique as TypeGraphique, Polarite } from "@/features/visionneuse/types";
import { useSombre } from "@/lib/useSombre";
import { ECHELLE_AFFICHAGE } from "./affichages";

/** Le thème de l'app, jamais la marque du projet : ce n'est pas le livrable. */
const VARIABLES = {
  clair: variablesDeMarque(null),
  sombre: variablesDeMarque({
    nom: null,
    sombre: true,
    couleurs: {},
    polices: {},
    series: [],
    logo: null,
  }),
};

/**
 * L'infobulle du graphique est réduite avec lui : à 18 px, elle se lit comme le texte de l'app.
 * Elle porte `text-xs` (celui de `chart.tsx`, qui l'emporte) et `text-body-sm`.
 */
const INFOBULLE_LISIBLE = {
  "--text-xs": "var(--text-slide-value)",
  "--text-xs--line-height": "var(--text-slide-value--line-height)",
  "--text-body-sm": "var(--text-slide-value)",
  "--text-body-sm--line-height": "var(--text-slide-value--line-height)",
};

/** Quatre chiffres clés côte à côte : à la taille d'un support, ils se chevauchent ici. */
const CHIFFRES_COTE_A_COTE = {
  "--text-figure-lg": "var(--text-slide-title)",
  "--text-figure-lg--line-height": "var(--text-slide-title--line-height)",
  "--text-figure-lg--letter-spacing": "var(--text-slide-title--letter-spacing)",
};

/** Taille d'un élément, suivie à chaque changement ; nulle avant la première mesure. */
export function useTaille(element: RefObject<HTMLElement | null>): {
  largeur: number;
  hauteur: number;
} {
  const [taille, setTaille] = useState({ largeur: 0, hauteur: 0 });
  useLayoutEffect(() => {
    const cible = element.current;
    if (!cible) return;
    const observateur = new ResizeObserver(([entree]) => {
      if (!entree) return;
      const { width: largeur, height: hauteur } = entree.contentRect;
      setTaille((t) => (t.largeur === largeur && t.hauteur === hauteur ? t : { largeur, hauteur }));
    });
    observateur.observe(cible);
    return () => observateur.disconnect();
  }, [element]);
  return taille;
}

/**
 * Un dessin qui échoue laisse une ligne à sa place, le reste de l'écran est intact. De nouvelles
 * `donnees` relèvent la garde, sans remonter un dessin sain.
 */
export class GardeDessin extends Component<
  { donnees: unknown; children: ReactNode },
  { echec: boolean }
> {
  override state = { echec: false };

  static getDerivedStateFromError() {
    return { echec: true };
  }

  override componentDidUpdate(avant: { donnees: unknown }) {
    if (this.state.echec && avant.donnees !== this.props.donnees) this.setState({ echec: false });
  }

  override render() {
    if (!this.state.echec) return this.props.children;
    return (
      <p role="alert" className="text-body-sm text-error-deep">
        Ce dessin a échoué. Les données restent disponibles par « Copier en CSV ».
      </p>
    );
  }
}

/** `largeur` et `hauteur` : tailles logiques, avant l'échelle. */
export function DessinHorsSupport({
  graphique,
  polarite,
  largeur,
  hauteur,
  echelle = ECHELLE_AFFICHAGE,
  legendeAnneau,
  hauteurCaseMax,
  variables,
}: {
  graphique: TypeGraphique;
  polarite: Polarite | null;
  largeur: number;
  hauteur: number;
  echelle?: number;
  legendeAnneau?: number;
  hauteurCaseMax?: number;
  /** Tailles de texte propres à l'endroit où l'on dessine. */
  variables?: Record<string, string>;
}) {
  const sombre = useSombre();
  const style = {
    ...(sombre ? VARIABLES.sombre : VARIABLES.clair),
    ...INFOBULLE_LISIBLE,
    ...(graphique.composition === "rangee_kpi" && CHIFFRES_COTE_A_COTE),
    ...variables,
    width: largeur,
    height: hauteur,
    transform: `scale(${echelle})`,
  } as CSSProperties;
  return (
    // La taille à l'écran : la taille logique, plus grande, n'élargit ni n'allonge le cadre.
    <div
      className="overflow-hidden"
      style={{ width: largeur * echelle, height: hauteur * echelle }}
    >
      <div
        data-dessin
        className="origin-top-left bg-canvas text-left font-sans text-ink antialiased"
        style={style}
      >
        <Graphique
          graphique={graphique}
          mesure={null}
          polarite={polarite}
          largeur={largeur}
          hauteur={hauteur}
          legendeAnneau={legendeAnneau}
          hauteurCaseMax={hauteurCaseMax}
        />
      </div>
    </div>
  );
}
