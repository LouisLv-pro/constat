import { useEffect, useState } from "react";
import { chercherFils, type Conversation } from "@/lib/conversations";
import { lienRubrique } from "@/lib/ui";
import { idsDeFilsAChercher, liensDeRelais } from "./compaction";

interface FilListe {
  id: string;
  titre: string;
  suiteDe?: string;
}

interface Props {
  fil: string | null;
  fils: readonly FilListe[];
  onOuvrir?: (fil: string) => void;
}

/**
 * Spec 54 : « Suite de <titre> » en tête du fil neuf, « Poursuivie dans <titre> » sur le fil quitté.
 * La liste ne porte que la première page des fils : le fil courant et son fil d'origine, quand ils
 * n'y sont pas, se cherchent par leur id.
 */
export function LiensRelais({ fil, fils, onOuvrir }: Props) {
  const [lus, setLus] = useState<Record<string, Conversation | null>>({});
  const aChercher = idsDeFilsAChercher(fil, fils, lus).join(",");
  useEffect(() => {
    if (aChercher === "") return;
    let actif = true;
    const ids = aChercher.split(",");
    void chercherFils(ids)
      .catch(() => [])
      .then((trouves) => {
        // Un fil absent est noté `null` : il n'est pas redemandé.
        const parId = ids.map((id) => [id, trouves.find((f) => f.id === id) ?? null]);
        if (actif) setLus((avant) => ({ ...avant, ...Object.fromEntries(parId) }));
      });
    return () => {
      actif = false;
    };
  }, [aChercher]);

  if (!fil) return null;
  const connus: readonly FilListe[] = [
    ...fils,
    ...Object.values(lus).filter((c): c is Conversation => c !== null),
  ];
  const courant = connus.find((f) => f.id === fil);
  const { precedent, suivants } = liensDeRelais(
    { id: fil, suite_de: courant?.suiteDe },
    connus.map((f) => ({ id: f.id, titre: f.titre, suite_de: f.suiteDe })),
  );
  const liens = [...(precedent ? [precedent] : []), ...suivants];
  if (liens.length === 0) return null;
  return (
    <nav
      aria-label="Conversations liées"
      className="flex flex-wrap gap-x-4 gap-y-1 border-b border-hairline px-4 py-1 text-body-sm"
    >
      {liens.map((lien) =>
        onOuvrir ? (
          <button
            key={lien.id}
            type="button"
            onClick={() => onOuvrir(lien.id)}
            className={`min-w-0 max-w-full truncate text-left ${lienRubrique}`}
          >
            {lien.libelle}
          </button>
        ) : (
          <span key={lien.id} className="text-mute">
            {lien.libelle}
          </span>
        ),
      )}
    </nav>
  );
}
