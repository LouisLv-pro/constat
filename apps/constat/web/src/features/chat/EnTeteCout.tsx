import { ShieldAlert } from "lucide-react";
import { texteCoutFil, type UsageFil } from "./coutFil";
import { MARQUEUR_PROJET_SENSIBLE } from "./modeleLocal";

interface Props {
  usage?: UsageFil;
  sensible: boolean;
}

/**
 * En-tête de la conversation : marqueur d'un projet sensible (spec 34) et coût cumulé du fil
 * avec son origine et la part lue en cache (spec 33).
 */
export function EnTeteCout({ usage, sensible }: Props) {
  const texteCout = texteCoutFil(usage);
  if (!sensible && !texteCout) return null;

  return (
    <div className="flex flex-wrap items-center gap-2">
      {sensible ? (
        <span
          title={MARQUEUR_PROJET_SENSIBLE}
          className="inline-flex shrink-0 items-center gap-1 rounded-sm border border-warning bg-warning-soft px-2 py-0.5 text-caption whitespace-nowrap text-warning-deep"
        >
          <ShieldAlert aria-hidden className="size-3.5 shrink-0" />
          {/* En-tête étroit (support ouvert) : l'icône seule, sinon le nom du projet n'a plus de place. */}
          <span className="sr-only @xl:not-sr-only">{MARQUEUR_PROJET_SENSIBLE}</span>
        </span>
      ) : null}
      {texteCout ? (
        <span
          className="hidden text-caption text-mute tabular-nums @2xl:inline"
          title="Coût cumulé dans cette conversation"
        >
          {texteCout}
        </span>
      ) : null}
    </div>
  );
}
