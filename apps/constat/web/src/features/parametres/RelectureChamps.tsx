import { Button } from "@/components/ui/button";
import { decouperChemin, type ChampARelire } from "./relecture";

interface Props {
  champs: ChampARelire[];
  rejets: string[];
  occupe: boolean;
  /** La fiche a des modifications non enregistrées : la sélection attend. */
  bloque: boolean;
  onBasculer: (champ: ChampARelire, coche: boolean) => void;
  onAppliquer: () => void;
  onAnnuler: () => void;
}

/** Libellé lisible d'un chemin : `colonnes.ca.unite` devient « ca : unité ». */
function libelleChemin(chemin: string): string {
  const colonne = decouperChemin(chemin);
  if (!colonne) return chemin === "titre" ? "Titre" : chemin === "grain" ? "Grain" : "Description";
  const champs: Record<string, string> = {
    libelle: "libellé",
    description: "description",
    unite: "unité",
  };
  return `${colonne.nom} : ${champs[colonne.champ] ?? colonne.champ}`;
}

/** Relecture par champ d'une proposition de l'assistant : valeur actuelle, proposition, case. */
export function RelectureChamps({
  champs,
  rejets,
  occupe,
  bloque,
  onBasculer,
  onAppliquer,
  onAnnuler,
}: Props) {
  const cochees = champs.filter((c) => c.coche).length;
  return (
    <section
      aria-label="Relecture de la proposition"
      className="grid gap-3 rounded-md border border-hairline p-3"
    >
      <p className="text-body-sm text-ink">
        Proposition de l'assistant. Rien n'est écrit avant « Appliquer la sélection ». Un champ déjà
        rempli est décoché.
      </p>
      {champs.length === 0 ? (
        <p className="text-body-sm text-mute">L'assistant n'a rien proposé de lisible.</p>
      ) : (
        <ul aria-label="Champs proposés" className="grid gap-2">
          {champs.map((champ) => (
            <li
              key={champ.chemin}
              className="grid gap-1 border-t border-hairline pt-2 first:border-t-0 first:pt-0"
            >
              <label className="flex items-center gap-2 text-body-sm-strong text-ink">
                <input
                  type="checkbox"
                  checked={champ.coche}
                  disabled={occupe || bloque}
                  onChange={(event) => onBasculer(champ, event.target.checked)}
                />
                {libelleChemin(champ.chemin)}
              </label>
              <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 pl-6 text-caption">
                <dt className="text-mute">Actuel</dt>
                <dd className="min-w-0 break-words text-ink">{champ.actuel || "(vide)"}</dd>
                <dt className="text-mute">Proposé</dt>
                <dd className="min-w-0 break-words text-ink">{champ.propose}</dd>
              </dl>
            </li>
          ))}
        </ul>
      )}
      {rejets.length > 0 ? (
        <div className="grid gap-1">
          <p className="text-caption text-mute">Écarté par le code</p>
          <ul aria-label="Propositions écartées" className="grid gap-0.5">
            {rejets.map((r, i) => (
              // Deux rejets peuvent avoir le même texte : le rang départage.
              <li key={`${i}:${r}`} className="text-caption text-mute">
                {r}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="flex gap-2">
        <Button
          type="button"
          size="sm"
          disabled={occupe || bloque || cochees === 0}
          onClick={onAppliquer}
        >
          Appliquer la sélection
        </Button>
        <Button type="button" variant="ghost" size="sm" disabled={occupe} onClick={onAnnuler}>
          Annuler
        </Button>
      </div>
    </section>
  );
}
