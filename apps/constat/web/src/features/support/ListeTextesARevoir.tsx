import { useState } from "react";
import { TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { libelleChamp } from "./edition";
import { champsInitiaux, corrections, reprendre, type TexteARevoir } from "./textesARevoir";

interface Props {
  textes: TexteARevoir[];
  occupe: boolean;
  /** Dans un cadre borné qui défile : l'action reste visible en pied. */
  enPied?: boolean;
  /** Reçoit les seuls textes réécrits. */
  onRejouer: (corrections: Record<string, string>) => void;
}

function lignesConstat(constat: string | undefined): string[] {
  if (!constat) return [];
  return constat
    .split("\n")
    .map((ligne) => ligne.trim())
    .filter(Boolean);
}

// Un champ par texte, avec les nombres ou le constat de sens en cause (specs 14 et 31).
export function ListeTextesARevoir({ textes, occupe, enPied = false, onRejouer }: Props) {
  const [saisies, setSaisies] = useState(() => champsInitiaux(textes));
  const aChiffres = textes.some((t) => (t.nombres?.length ?? 0) > 0);
  const aSens = textes.some((t) => t.raison === "sens" || Boolean(t.constat));

  const consigne =
    aChiffres && aSens
      ? "Ces textes citent des chiffres ou un sens que les nouvelles données ne confirment plus. Réécris-les, puis rejoue."
      : aSens
        ? "Le sens de ces textes ne correspond plus aux nouvelles données. Réécris-les, puis rejoue."
        : "Ces textes citent des chiffres que les nouvelles données ne confirment plus. Réécris-les, puis rejoue.";

  return (
    <div className="grid gap-3">
      <p className="text-body-sm text-ink">{consigne}</p>
      {textes.map((t, index) => {
        const nombres = t.nombres ?? [];
        const constats = lignesConstat(t.constat);
        const detail =
          nombres.length > 0
            ? `chiffres en cause : ${nombres.map(String).join(", ")}`
            : t.raison === "sens" || constats.length > 0
              ? "sens à revoir"
              : "";
        const idConstat = constats.length > 0 ? `constat-sens-${index}` : undefined;
        const proposition = t.raison === "sens" ? undefined : t.proposition;
        const libelle = libelleChamp(t.chemin);

        return (
          <div key={t.chemin} className="grid gap-1.5">
            <label className="grid gap-1">
              <span className="text-caption text-mute">
                {libelle}
                {detail ? ` (${detail})` : ""}
              </span>
              <Textarea
                value={saisies[t.chemin] ?? t.texte}
                aria-describedby={idConstat}
                onChange={(event) => setSaisies((s) => ({ ...s, [t.chemin]: event.target.value }))}
                className="min-h-16 text-body-sm"
              />
            </label>
            {constats.length > 0 ? (
              <div
                id={idConstat}
                className="grid gap-1 rounded-sm bg-warning-soft px-2.5 py-1.5 text-warning-deep"
              >
                <p className="flex items-center gap-1 text-caption font-medium">
                  <TriangleAlert aria-hidden className="size-3 shrink-0" />
                  Sens à revoir
                </p>
                <ul className="grid gap-0.5 text-body-sm">
                  {constats.map((ligne, rang) => (
                    <li key={rang}>{ligne}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {proposition ? (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-hairline bg-canvas-soft px-2.5 py-1.5 text-body-sm">
                <p className="min-w-0 flex-1 text-body">
                  <span className="text-caption text-mute">Proposition : </span>
                  <span className="text-ink">{proposition}</span>
                </p>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={occupe}
                  aria-label={`Reprendre la proposition pour ${libelle}`}
                  onClick={() => setSaisies((s) => reprendre(s, t))}
                >
                  Reprendre
                </Button>
              </div>
            ) : null}
          </div>
        );
      })}
      <div
        className={enPied ? "sticky bottom-0 border-t border-hairline bg-canvas py-2" : undefined}
      >
        <Button
          type="button"
          disabled={occupe}
          onClick={() => onRejouer(corrections(textes, saisies))}
        >
          Rejouer avec ces textes
        </Button>
      </div>
    </div>
  );
}
