// Spec 112 : les versions d'un tableau de bord. En choisir une ancienne la montre en lecture seule.

import { useState, type Ref } from "react";
import { ChevronDown, History } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { formaterDateHeure } from "@/lib/format";
import { listerVersionsTableau, type VersionTableau } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";

const ORIGINES: Record<VersionTableau["origine"], string> = {
  agent: "Par l'agent",
  retablie: "Version rétablie",
  grille: "Mise en page changée",
};

interface Props {
  /** Le bouton, pour lui rendre le focus. */
  ref?: Ref<HTMLButtonElement>;
  projet: string;
  tableau: string;
  /** La version courante du tableau. */
  courante: number;
  /** La version affichée. */
  affichee: number;
  /** `null` : revenir à la version courante. */
  onChoisir: (version: VersionTableau | null) => void;
}

export function MenuVersions({ ref, projet, tableau, courante, affichee, onChoisir }: Props) {
  // Relues à chaque ouverture ; les précédentes restent le temps de la lecture.
  const [versions, setVersions] = useState<VersionTableau[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);

  function charger() {
    listerVersionsTableau(projet, tableau).then(
      (lues) => {
        setVersions([...lues].sort((a, b) => b.version - a.version));
        setErreur(null);
      },
      (e: unknown) => setErreur(messageErreur(e)),
    );
  }
  // Une version illisible n'est pas dans la liste : si c'est la dernière, celle d'avant n'est pas
  // l'actuelle pour autant, et se rétablit.
  const derniere = Math.max(courante, versions?.[0]?.version ?? 0);

  return (
    <DropdownMenu onOpenChange={(ouvert) => ouvert && charger()}>
      <DropdownMenuTrigger asChild>
        <Button
          ref={ref}
          type="button"
          variant="ghost"
          size="sm"
          aria-label={`Versions du tableau de bord, version ${affichee} affichée`}
        >
          <History aria-hidden />
          <span className="tabular-nums">v{affichee}</span>
          <ChevronDown aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72 dark:border dark:border-hairline">
        <p className="px-1.5 py-1 text-caption text-mute">
          {versions || erreur ? "Versions" : "Lecture des versions…"}
        </p>
        {erreur !== null ? (
          <p role="alert" className="px-1.5 py-1 text-body-sm text-error-deep">
            {erreur}
          </p>
        ) : null}
        {versions ? (
          <DropdownMenuRadioGroup
            aria-label="Versions"
            value={String(affichee)}
            onValueChange={(valeur) => {
              const choisie = versions.find((v) => String(v.version) === valeur);
              if (choisie) onChoisir(choisie.version === derniere ? null : choisie);
            }}
          >
            {versions.map(({ version, cree_le, origine }) => (
              <DropdownMenuRadioItem key={version} value={String(version)}>
                <span className="grid min-w-0 gap-0.5">
                  <span className="text-ink">
                    Version {version}
                    {version === derniere ? " (actuelle)" : ""}
                  </span>
                  <span className="text-caption text-body">
                    {ORIGINES[origine] ?? origine}, {formaterDateHeure(cree_le)}
                  </span>
                </span>
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
