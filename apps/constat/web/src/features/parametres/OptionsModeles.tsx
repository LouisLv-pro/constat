import { SelectGroup, SelectItem, SelectLabel } from "@/components/ui/select";
import type { GroupeSelecteur } from "@/features/chat/selecteurModele";

interface Props {
  /** Groupes rendus par `groupesSelecteur` (spec 73) : fournisseurs connectés, modèles actifs. */
  groupes: GroupeSelecteur[];
  /** Modèle enregistré : s'il n'est plus proposé, une ligne grisée le garde lisible. */
  valeur: string | null;
  nomValeur?: string;
  /** Ids refusés par le serveur (`permis: false`, liste fixée par `CONSTAT_MODELES_PERMIS`). */
  nonPermis?: ReadonlySet<string>;
}

/**
 * Spec 73 : options des sélecteurs du projet (rubrique Modèles) et d'un agent (rubrique Agents),
 * groupées par fournisseur, avec la même fonction de tri et de filtre que la conversation.
 */
export function OptionsModeles({ groupes, valeur, nomValeur, nonPermis }: Props) {
  const proposes = groupes.flatMap((g) => g.modeles);
  const absent = valeur !== null && !proposes.some((o) => o.id === valeur);
  return (
    <>
      {absent ? (
        <SelectItem value={valeur} disabled>
          {nomValeur ?? valeur} (indisponible)
        </SelectItem>
      ) : null}
      {groupes.map((groupe) => (
        <SelectGroup key={groupe.fournisseur.id}>
          <SelectLabel>
            {groupe.fournisseur.nom}
            {groupe.locale ? " · local" : ""}
          </SelectLabel>
          {groupe.modeles.map((option) => (
            <SelectItem
              key={option.id}
              value={option.id}
              disabled={option.grise || nonPermis?.has(option.id)}
            >
              {option.nom}
              {option.mention ? ` (${option.mention})` : ""}
            </SelectItem>
          ))}
        </SelectGroup>
      ))}
    </>
  );
}
