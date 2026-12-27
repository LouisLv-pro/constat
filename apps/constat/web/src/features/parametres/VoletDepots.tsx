import { useState } from "react";
import { Button } from "@/components/ui/button";
import { lireDepots, type EntreeDepot } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";

function quand(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString("fr-FR");
}

/** Journal des dépôts d'une source (spec 27), lu à la demande. */
export function VoletDepots({ projet, table }: { projet: string; table: string }) {
  const [depots, setDepots] = useState<EntreeDepot[] | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  async function lire() {
    setOccupe(true);
    setErreur(null);
    try {
      setDepots(await lireDepots(projet, table));
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  return (
    <section aria-labelledby="titre-depots" className="grid gap-2">
      <h3 id="titre-depots" className="text-body-sm-strong text-ink">
        Dépôts
      </h3>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe}
          onClick={() => void lire()}
        >
          {depots ? "Actualiser le journal" : "Afficher le journal"}
        </Button>
      </div>
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
      {depots && depots.length === 0 ? (
        <p className="text-body-sm text-mute">Aucun dépôt journalisé.</p>
      ) : null}
      {depots && depots.length > 0 ? (
        <ol aria-label={`Dépôts de ${table}, du plus récent au plus ancien`} className="grid gap-2">
          {depots.map((depot) => (
            <li
              key={`${depot.depose_le}-${depot.empreinte}`}
              className="grid gap-0.5 rounded-sm border border-hairline p-2 text-body-sm"
            >
              <p className="text-ink">
                {quand(depot.depose_le)} · {depot.lignes} lignes
              </p>
              {depot.derive.length === 0 ? (
                <p className="text-caption text-mute">Premier dépôt, pas de dérive.</p>
              ) : (
                <ul className="grid list-disc gap-0.5 pl-5 text-caption text-mute">
                  {depot.derive.map((constat, rang) => (
                    <li key={`${constat.type}-${rang}`}>{constat.detail}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}
