// Spec 43 : liste en lecture seule des raccourcis clavier, tirée directement du registre unique.
// Réutilisée par la rubrique « Raccourcis » des Paramètres et par la boîte d'aide `?`.
import { estMac } from "@/features/parametres/rubriques";
import { formaterRaccourci } from "./raccourcis";
import {
  creerRegistre,
  raccourcisDuRegistre,
  type EntreeRaccourci,
  type GroupeCommande,
} from "./registre";

interface GroupeRaccourcis {
  groupe: GroupeCommande;
  entrees: EntreeRaccourci[];
}

function regrouperRaccourcis(entrees: readonly EntreeRaccourci[]): GroupeRaccourcis[] {
  const groupes: GroupeRaccourcis[] = [];
  for (const entree of entrees) {
    const existant = groupes.find((g) => g.groupe === entree.groupe);
    if (existant) existant.entrees.push(entree);
    else groupes.push({ groupe: entree.groupe, entrees: [entree] });
  }
  return groupes;
}

const GROUPES_RACCOURCIS = regrouperRaccourcis(raccourcisDuRegistre(creerRegistre()));

export function ListeRaccourcis() {
  const mac = estMac();

  return (
    <div className="grid gap-4">
      <p className="text-caption text-mute">
        Les touches [, ] et \ se lisent à leur position sur un clavier QWERTY, sans Option ni Maj :
        en AZERTY, [ et ] sont les deux touches à droite du P.
      </p>
      {GROUPES_RACCOURCIS.map(({ groupe, entrees }) => (
        <section key={groupe} aria-label={groupe} className="grid gap-1.5">
          <h3 className="text-caption text-mute">{groupe}</h3>
          <ul className="divide-y divide-hairline rounded-md border border-hairline bg-canvas">
            {entrees.map((entree) => (
              <li
                key={entree.id}
                className="flex items-center justify-between gap-3 px-3 py-2 text-body-sm"
              >
                <span className="text-ink">{entree.libelle}</span>
                <kbd className="shrink-0 rounded-xs border border-hairline bg-canvas-soft px-1.5 py-0.5 font-mono text-caption-mono text-ink">
                  {formaterRaccourci(entree.raccourci, mac)}
                </kbd>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
