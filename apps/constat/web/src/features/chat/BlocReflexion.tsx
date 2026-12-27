import { useEffect, useRef, useState } from "react";
import { ChevronRight } from "lucide-react";
import { classes, focusRing } from "@/lib/ui";
import { libelleReflexionFinie } from "./fluxTour";
import { Markdown } from "./Markdown";

interface Props {
  /** Le raisonnement du message (contenu non fiable, rendu par `Markdown`). */
  texte: string;
  /** La réflexion est en cours : le bloc se déroule et suit son propre bas. */
  enCours: boolean;
  /** Durée mesurée à la réception ; `null` sans durée (fil rechargé). */
  dureeMs: number | null;
}

const CLASSES_TEXTE = "text-body-sm text-mute";

/**
 * Spec 83 : bloc « Réflexion » pendant le tour, replié en « A réfléchi pendant N s » une fois la
 * réflexion finie. Hauteur limitée à environ quatre lignes pendant la réflexion, qui défile
 * d'elle-même jusqu'au bas de son texte. Rendu par `Markdown`, jamais de HTML injecté.
 */
export function BlocReflexion({ texte, enCours, dureeMs }: Props) {
  const [ouvert, setOuvert] = useState(false);
  const zoneTexte = useRef<HTMLDivElement>(null);

  // Le bloc suit le bas de son propre texte, pas le défilement de la page.
  useEffect(() => {
    const element = zoneTexte.current;
    if (!enCours || !element) return;
    element.scrollTop = element.scrollHeight;
  }, [texte, enCours]);

  if (texte === "") return null;

  if (enCours) {
    return (
      <div
        className={classes(
          "grid gap-1 rounded-md border border-hairline bg-canvas-soft p-2",
          "animate-in duration-200 ease-out fade-in motion-reduce:animate-none",
        )}
      >
        <p className="text-caption text-mute">Réflexion</p>
        <div ref={zoneTexte} className="max-h-24 overflow-y-auto">
          <div className={CLASSES_TEXTE}>
            <Markdown>{texte}</Markdown>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="grid gap-1">
      <button
        type="button"
        aria-expanded={ouvert}
        onClick={() => setOuvert((valeur) => !valeur)}
        className={classes(
          // Couleur au survol : `transition-appui` des boutons (spec 66, `ease` en 150 ms).
          "group inline-flex w-fit items-center gap-1 rounded-sm text-caption text-mute transition-appui hover:text-ink motion-reduce:transition-none",
          focusRing,
        )}
      >
        <ChevronRight
          aria-hidden
          className={classes(
            // Un élément déjà à l'écran qui pivote : `ease-in-out` (DESIGN.md, Motion).
            "size-3 shrink-0 transition-transform duration-150 ease-in-out motion-reduce:transition-none",
            ouvert && "rotate-90",
          )}
        />
        {libelleReflexionFinie(dureeMs)}
      </button>
      {ouvert ? (
        <div
          className={classes(
            "rounded-md border border-hairline bg-canvas-soft p-2",
            "animate-in duration-200 ease-out fade-in motion-reduce:animate-none",
          )}
        >
          <div className={CLASSES_TEXTE}>
            <Markdown>{texte}</Markdown>
          </div>
        </div>
      ) : null}
    </div>
  );
}
