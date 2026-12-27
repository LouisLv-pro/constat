// Spec 70 : archiver une ligne la retire et garde « Annuler » pendant 5 secondes, pour les
// projets et les supports comme pour les conversations (contrôleur de `conversations/liste.ts`).
import { useEffect, useState } from "react";
import {
  creerAnnulationArchivage,
  type BandeauArchivage as Bandeau,
} from "@/features/conversations/liste";
import { classes, focusRing } from "@/lib/ui";
import { useDernier } from "@/lib/useDernier";

/** `archiver(id, archive)` écrit l'état ; une erreur remonte à l'appelant de `archiver`/`annuler`. */
export function useArchivageAnnulable(
  archiver: (id: string, archive: boolean) => Promise<void>,
  message: string,
) {
  const [bandeau, setBandeau] = useState<Bandeau | null>(null);
  // Le contrôleur est créé une fois : il lit toujours le dernier `archiver` reçu.
  const lireArchiver = useDernier(archiver);
  const [controleur] = useState(() => {
    const c = creerAnnulationArchivage({
      archiver: (id, archive) => lireArchiver()(id, archive),
      surChangement: () => setBandeau(c.bandeau()),
      message,
    });
    return c;
  });
  useEffect(() => () => controleur.fermer(), [controleur]);
  return {
    bandeau,
    archiver: (id: string, titre: string) => controleur.archiver({ id, titre }),
    annuler: () => controleur.annuler(),
  };
}

/** Région annoncée toujours présente : le bandeau « Annuler » y arrive et en part. */
export function BandeauAnnuler({
  bandeau,
  onAnnuler,
}: {
  bandeau: Bandeau | null;
  onAnnuler: () => void;
}) {
  return (
    <div role="status" className="empty:hidden">
      {bandeau ? (
        <div className="flex items-center justify-between gap-2 rounded-sm bg-canvas-soft-2 px-2 py-1 text-body-sm text-ink">
          <span>{bandeau.message}</span>
          <button
            type="button"
            onClick={onAnnuler}
            className={classes("rounded-sm px-1 text-body-sm-strong text-link", focusRing)}
          >
            Annuler
          </button>
        </div>
      ) : null}
    </div>
  );
}

/** Lien d'en-tête de groupe : « 1 archivé », « 3 archivées »… ; bascule la vue des archivées. */
export function LienArchives({
  nombre,
  feminin = false,
  actif,
  onBasculer,
}: {
  nombre: number;
  feminin?: boolean;
  actif: boolean;
  onBasculer: () => void;
}) {
  if (nombre === 0 && !actif) return null;
  const libelle = `${nombre} archivé${feminin ? "e" : ""}${nombre > 1 ? "s" : ""}`;
  return (
    <button
      type="button"
      aria-pressed={actif}
      onClick={onBasculer}
      className={classes(
        "shrink-0 rounded-sm px-1 text-caption hover:underline",
        actif ? "text-ink" : "text-link",
        focusRing,
      )}
    >
      {libelle}
    </button>
  );
}
