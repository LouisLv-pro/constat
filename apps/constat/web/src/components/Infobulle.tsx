import type { ComponentProps, FocusEvent, ReactElement } from "react";
import { Slot } from "radix-ui";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { formaterRaccourci } from "@/features/palette/raccourcis";
import { estMac } from "@/features/parametres/rubriques";
import { dernierGesteAuClavier } from "@/lib/modalite";

interface Props {
  /** Texte de l'infobulle (le libellé du contrôle, ou son texte entier s'il est tronqué). */
  libelle: string;
  /** Raccourci canonique du registre (« Mod+. ») : « ⌘. » sur macOS, « Ctrl+. » ailleurs. */
  raccourci?: string;
  cote?: ComponentProps<typeof TooltipContent>["side"];
  /**
   * L'infobulle décrit-elle le contrôle pour un lecteur d'écran ? Par défaut, oui seulement si
   * elle ajoute quelque chose à son `aria-label` (raccourci, précision).
   */
  annoncee?: boolean;
  /** Le contrôle : il garde son propre nom accessible (`aria-label` ou texte). */
  children: ReactElement;
}

/**
 * Entre le déclencheur et le contrôle, toujours présent (l'arbre ne change pas avec `retirer`, le
 * contrôle garde son nœud et son focus). Avec `retirer`, ôte l'`aria-describedby` que
 * `TooltipTrigger` pose à l'ouverture vers l'infobulle ; celui du contrôle lui-même (une raison de
 * verrou) reste, `Slot` ne le recevant plus que de l'enfant.
 */
function Description({
  retirer,
  "aria-describedby": description,
  ...props
}: ComponentProps<typeof Slot.Root> & { retirer: boolean }) {
  return <Slot.Root {...props} aria-describedby={retirer ? undefined : description} />;
}

/** Spec 68 : l'infobulle s'ouvre au focus clavier, pas au focus rendu après un clic. */
function ouvrirAuFocusClavier(event: FocusEvent) {
  if (!dernierGesteAuClavier()) event.preventDefault();
}

/**
 * Spec 68 : infobulle au thème, en remplacement de l'attribut `title`. Elle ne décrit le contrôle
 * (`aria-describedby`) que si elle ajoute quelque chose à son nom (un raccourci, une précision) :
 * sinon un lecteur d'écran annoncerait deux fois le même libellé.
 */
export function Infobulle({ libelle, raccourci, cote, annoncee, children }: Props) {
  const nom = (children.props as { "aria-label"?: unknown })["aria-label"];
  const ajoute = annoncee ?? (raccourci !== undefined || libelle !== nom);
  return (
    <Tooltip>
      <TooltipTrigger asChild onFocus={ouvrirAuFocusClavier}>
        <Description retirer={!ajoute}>{children}</Description>
      </TooltipTrigger>
      <TooltipContent side={cote}>
        {libelle}
        {raccourci ? (
          <kbd className="font-sans text-caption opacity-70">
            {formaterRaccourci(raccourci, estMac())}
          </kbd>
        ) : null}
      </TooltipContent>
    </Tooltip>
  );
}
