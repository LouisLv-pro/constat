// Spec 89 : menus de l'édition en cours. Ils listent tous les choix reçus du serveur, dans son
// ordre ; un choix impossible est grisé avec la raison calculée par Python, affichée telle quelle.

import { useId, useState, type ReactNode } from "react";
import { Check, ChevronDown, LayoutTemplate } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { OptionGabarit } from "@/lib/projets";
import { classes, inactif } from "@/lib/ui";
import { libelleGabarit } from "./editionEnCours";

export interface OptionMenu {
  valeur: string;
  libelle: string;
  possible: boolean;
  raison?: string;
}

/**
 * Un menu de l'édition ne s'ouvre pas pendant un aperçu. Son bouton passe en `aria-disabled` et non
 * en `disabled` : il garde le focus que la fermeture du menu lui rend.
 */
export function useOuverture(occupe: boolean) {
  const [ouvert, setOuvert] = useState(false);
  if (occupe && ouvert) setOuvert(false);
  return {
    open: ouvert && !occupe,
    onOpenChange: (suivant: boolean) => setOuvert(suivant && !occupe),
  };
}

/** Un menu de choix : déclencheur « <nom> : <actuel> », un élément par option reçue. */
export function MenuPossibles({
  nom,
  icone,
  options,
  actuel,
  libelleAutre,
  occupe = false,
  onChoisir,
}: {
  nom: string;
  icone: ReactNode;
  options: readonly OptionMenu[];
  actuel: string;
  /** Libellé du déclencheur quand `actuel` n'est aucune des options. */
  libelleAutre?: string;
  occupe?: boolean;
  onChoisir: (valeur: string) => void;
}) {
  const prefixe = useId();
  const ouverture = useOuverture(occupe);
  const libelleActuel = options.find((o) => o.valeur === actuel)?.libelle ?? libelleAutre ?? actuel;
  return (
    <DropdownMenu {...ouverture}>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-disabled={occupe || undefined}
          aria-label={`${nom} : ${libelleActuel}`}
          className={classes("min-w-0 justify-start", inactif)}
        >
          {icone}
          <span className="min-w-0 truncate">{libelleActuel}</span>
          <ChevronDown aria-hidden className="ml-auto" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-72">
        {options.map((option, i) => {
          const idRaison = `${prefixe}-raison-${i}`;
          const raison = option.possible ? null : (option.raison ?? null);
          return (
            <DropdownMenuItem
              key={option.valeur}
              disabled={!option.possible}
              aria-describedby={raison ? idRaison : undefined}
              onSelect={() => {
                if (option.possible && option.valeur !== actuel) onChoisir(option.valeur);
              }}
              // Grisé par la couleur du libellé seulement : la raison reste lisible.
              className="items-start data-disabled:opacity-100"
            >
              <span className="grid min-w-0 flex-1 gap-0.5">
                <span
                  className={option.possible ? "text-body-sm text-ink" : "text-body-sm text-mute"}
                >
                  {option.libelle}
                </span>
                {raison ? (
                  <span id={idRaison} className="text-caption text-body">
                    {raison}
                  </span>
                ) : null}
              </span>
              {option.valeur === actuel ? (
                <Check aria-label="actuel" className="mt-0.5 size-3.5 text-ink" />
              ) : null}
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Menu de gabarit d'une diapositive : les cinq gabarits reçus, les impossibles grisés. */
export function MenuGabarit({
  options,
  actuel,
  occupe = false,
  onChoisir,
}: {
  options: readonly OptionGabarit[];
  actuel: string;
  occupe?: boolean;
  onChoisir: (gabarit: string) => void;
}) {
  return (
    <MenuPossibles
      nom="Gabarit"
      icone={<LayoutTemplate aria-hidden />}
      options={options.map((o) => ({
        valeur: o.gabarit,
        libelle: libelleGabarit(o.gabarit),
        possible: o.possible,
        raison: o.raison,
      }))}
      actuel={actuel}
      occupe={occupe}
      onChoisir={onChoisir}
    />
  );
}
