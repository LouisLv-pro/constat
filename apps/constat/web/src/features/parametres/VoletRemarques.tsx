import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import type { Profil } from "@/lib/projets";
import { ignorer, remarquesDeSource } from "./remarques";

/** Volet « Ce que le code a remarqué » d'une source (spec 39). */
export function VoletRemarques({ profil }: { profil: Profil }) {
  const idTitre = useId();
  const [ignorees, setIgnorees] = useState<string[]>([]);

  const toutes = remarquesDeSource(profil);
  const visibles = ignorees.reduce(ignorer, toutes);

  return (
    <section aria-labelledby={idTitre} className="grid gap-2">
      <h3 id={idTitre} className="text-body-sm-strong text-ink">
        Ce que le code a remarqué
      </h3>

      {profil.inference_partielle ? (
        <p role="status" className="rounded-sm bg-warning-soft p-2 text-body-sm text-warning-deep">
          Inférence partielle : le délai a été dépassé au dépôt, certains constats ou types ont été
          sautés.
        </p>
      ) : null}

      {toutes.length === 0 ? (
        <p className="text-body-sm text-mute">Aucune remarque sur cette source.</p>
      ) : visibles.length === 0 ? (
        <p className="text-body-sm text-mute">Toutes les remarques ont été ignorées.</p>
      ) : (
        <ul aria-label={`Remarques sur la source ${profil.table}`} className="grid gap-1">
          {visibles.map((remarque) => (
            <li
              key={remarque.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-hairline p-2 text-body-sm"
            >
              <span className="text-ink">{remarque.texte}</span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                aria-label={`Ignorer : ${remarque.texte}`}
                onClick={() => setIgnorees((liste) => [...liste, remarque.id])}
              >
                Ignorer
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
