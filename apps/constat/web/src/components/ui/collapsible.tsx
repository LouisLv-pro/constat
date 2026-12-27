import { cn } from "cn";
import { Collapsible as CollapsiblePrimitive } from "radix-ui";

function Collapsible({ ...props }: React.ComponentProps<typeof CollapsiblePrimitive.Root>) {
  return <CollapsiblePrimitive.Root data-slot="collapsible" {...props} />;
}

function CollapsibleTrigger({
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.CollapsibleTrigger>) {
  return <CollapsiblePrimitive.CollapsibleTrigger data-slot="collapsible-trigger" {...props} />;
}

function CollapsibleContent({
  className,
  anime = false,
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.CollapsibleContent> & {
  /**
   * Spec 67 : hauteur et opacité animées (200 ms à l'ouverture, 150 ms à la fermeture). Réservé
   * aux repliables hors du fil : ceux du fil restent immédiats (le fil rattrape son défilement).
   */
  anime?: boolean;
}) {
  return (
    <CollapsiblePrimitive.CollapsibleContent
      data-slot="collapsible-content"
      className={cn(
        // `-m-1 p-1` : l'anneau de focus des contrôles du contenu n'est pas rogné par le masque.
        // `overflow-clip`, pas `hidden` (spec 106) : un focus pendant l'ouverture ferait défiler le
        // contenu, et les lignes bougeraient sous le pointeur.
        anime &&
          "-m-1 overflow-clip p-1data-open:animate-repliable-ouvrir data-closed:animate-repliable-fermer motion-reduce:data-open:animate-none motion-reduce:data-closed:animate-none",
        className,
      )}
      {...props}
    />
  );
}

export { Collapsible, CollapsibleTrigger, CollapsibleContent };
