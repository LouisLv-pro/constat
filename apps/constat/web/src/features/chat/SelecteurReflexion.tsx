import { useState } from "react";
import { Brain, ChevronDown } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { estNiveauReflexion, type NiveauReflexion } from "@/lib/etatInterface";
import { classes, declencheurBarre } from "@/lib/ui";
import { boutonReflexion, menuReflexion } from "./reflexion";
import { useRenduTenu } from "./useRenduTenu";

interface Props {
  /** Niveaux du modèle retenu (`capacites.niveaux_raisonnement`). */
  niveaux: readonly string[];
  /** Défaut du fournisseur pour ce modèle (`reflexion_defaut`), ou `null`. */
  defaut: string | null;
  /** Défaut du harnais (`niveau_raisonnement` du catalogue), ou `null`. */
  defautHarnais?: string | null;
  /** Niveau de la conversation ; `null` : Auto. */
  courant: NiveauReflexion | null;
  /** Niveau fixé par l'agent choisi, ou `null`. */
  niveauAgent: string | null;
  /** L'état du fil n'est pas lu : ni son modèle ni son niveau ne sont connus. */
  filNonLu?: boolean;
  /** Fenêtre étroite : l'icône seule, le nom accessible reste complet. */
  compact: boolean;
  disabled?: boolean;
  onChoisir: (niveau: NiveauReflexion | null) => void;
}

const AUTO = "auto";
const SANS_NIVEAU = "Ce modèle ne déclare pas de niveau de réflexion.";

/**
 * Sélecteur « Réflexion » de la barre d'actions (spec 61, amendée par la spec 82) : le niveau de
 * la conversation, choisi parmi ceux du modèle retenu. Toujours affiché : pour un modèle sans
 * niveau, « Auto » inactif avec l'infobulle qui l'explique ; verrouillé, avec sa raison, quand
 * l'agent choisi fixe le niveau.
 */
export function SelecteurReflexion({
  niveaux,
  defaut,
  defautHarnais = null,
  courant,
  niveauAgent,
  filNonLu = false,
  compact,
  disabled = false,
  onChoisir,
}: Props) {
  const [ouvert, setOuvert] = useState(false);
  const menu = menuReflexion(niveaux, defaut, courant, defautHarnais);
  const bouton = boutonReflexion({ courant, agent: niveauAgent, niveaux });
  const verrou = bouton.verrouille || disabled;
  const lu = menu ? { nom: bouton.libelle, grise: verrou } : { nom: "Auto", grise: true };
  const tenu = useRenduTenu("reflexion", filNonLu ? null : lu);
  if (!menu) {
    return (
      <Infobulle libelle={filNonLu ? "Niveau du fil, pas encore lu" : SANS_NIVEAU}>
        <Button
          type="button"
          variant="ghost"
          aria-label={filNonLu ? "Réflexion : celle du fil, pas encore lue" : "Réflexion : Auto"}
          aria-disabled="true"
          className={classes(
            declencheurBarre,
            "h-7 w-auto cursor-not-allowed font-normal hover:bg-transparent",
            tenu?.grise !== false && "opacity-60",
          )}
        >
          <Brain aria-hidden className="size-4 shrink-0" />
          {compact ? null : (
            <>
              <span className="truncate">{tenu?.nom ?? "Réflexion"}</span>
              <ChevronDown aria-hidden className="size-3.5 shrink-0" />
            </>
          )}
        </Button>
      </Infobulle>
    );
  }
  const idRaison = "raison-reflexion";
  // Le verrou qui s'active referme le menu : il ne doit pas se rouvrir seul quand il tombe.
  if (verrou && ouvert) setOuvert(false);

  return (
    <DropdownMenu
      // Verrouillé : le bouton reste focalisable (la raison reste lisible) mais le menu ne s'ouvre pas.
      open={ouvert && !verrou}
      onOpenChange={(o) => setOuvert(o && !verrou)}
    >
      {/* La raison d'un verrou est déjà la description du bouton (`idRaison`) : l'infobulle ne
          s'annonce pas une seconde fois. */}
      <Infobulle libelle={bouton.raison ?? bouton.nomAccessible} annoncee={false}>
        <DropdownMenuTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            aria-label={bouton.nomAccessible}
            aria-disabled={bouton.verrouille || disabled || undefined}
            aria-describedby={bouton.raison ? idRaison : undefined}
            className={classes(
              declencheurBarre,
              "h-7 w-auto font-normal",
              (bouton.verrouille || disabled) &&
                "cursor-not-allowed opacity-60 hover:bg-transparent",
            )}
          >
            <Brain aria-hidden className="size-4 shrink-0" />
            {compact ? null : (
              <>
                <span className="truncate">{bouton.libelle}</span>
                <ChevronDown aria-hidden className="size-3.5 shrink-0" />
              </>
            )}
          </Button>
        </DropdownMenuTrigger>
      </Infobulle>
      {bouton.raison ? (
        <span id={idRaison} className="sr-only">
          {bouton.raison}
        </span>
      ) : null}
      <DropdownMenuContent sansAnimation side="top" align="start" className="w-auto min-w-56">
        <DropdownMenuRadioGroup
          value={courant ?? AUTO}
          onValueChange={(valeur) => onChoisir(estNiveauReflexion(valeur) ? valeur : null)}
        >
          {menu.map((option) => (
            <DropdownMenuRadioItem key={option.valeur ?? AUTO} value={option.valeur ?? AUTO}>
              <span className="grid">
                <span className="text-ink">{option.libelle}</span>
                {option.mention ? (
                  <span className="text-caption text-mute">{option.mention}</span>
                ) : null}
              </span>
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
