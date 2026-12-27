import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { apercuSource, type ApercuSource } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { TEXTE_CHARGEMENT } from "./formulaires";

function cellulesDeLigne(
  ligne: Record<string, unknown> | unknown[],
  colonnes: readonly string[],
): string[] {
  if (Array.isArray(ligne)) {
    return colonnes.map((_, i) =>
      ligne[i] === null || ligne[i] === undefined ? "" : String(ligne[i]),
    );
  }
  return colonnes.map((c) => {
    const v = ligne[c];
    return v === null || v === undefined ? "" : String(v);
  });
}

/** Volet « Aperçu » d'une source (spec 48), lu à la demande par `apercu_source`. */
export function VoletApercu({ projet, table }: { projet: string; table: string }) {
  const idTitre = useId();
  const [apercu, setApercu] = useState<ApercuSource | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  async function charger() {
    setOccupe(true);
    setErreur(null);
    try {
      setApercu(await apercuSource(projet, table));
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  return (
    <section aria-labelledby={idTitre} className="grid min-w-0 gap-2">
      <h3 id={idTitre} className="text-body-sm-strong text-ink">
        Aperçu
      </h3>
      <p className="text-caption text-mute">
        50 premières lignes et 30 colonnes au plus ; cellules coupées à 60 caractères, colonnes
        sensibles masquées.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe}
          onClick={() => void charger()}
        >
          {apercu ? "Actualiser l'aperçu" : "Afficher l'aperçu"}
        </Button>
        {occupe ? (
          <span role="status" className="text-caption text-mute">
            {TEXTE_CHARGEMENT}
          </span>
        ) : null}
      </div>
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
      {apercu && apercu.lignes.length === 0 ? (
        <p className="text-body-sm text-mute">Aucune ligne dans cette source.</p>
      ) : null}
      {apercu && apercu.lignes.length > 0 ? (
        <div className="max-h-72 max-w-full overflow-auto rounded-sm border border-hairline">
          <table className="w-full text-left text-caption">
            <caption className="sr-only">Aperçu des données de {table}</caption>
            <thead className="sticky top-0 bg-canvas-soft text-caption-mono text-mute">
              <tr>
                {apercu.colonnes.map((col) => (
                  <th
                    key={col}
                    scope="col"
                    className="border-b border-hairline px-2 py-1.5 font-normal whitespace-nowrap"
                  >
                    {col}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {apercu.lignes.map((ligne, rang) => (
                <tr key={rang} className="border-t border-hairline">
                  {cellulesDeLigne(ligne, apercu.colonnes).map((cellule, colIdx) => (
                    <td key={`${rang}:${colIdx}`} className="px-2 py-1 whitespace-nowrap text-ink">
                      {cellule}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
