import * as React from "react";
import { cn } from "cn";
import { Tooltip as TooltipPrimitive } from "radix-ui";

/**
 * Spec 68 : un seul fournisseur, à la racine. La première infobulle attend 400 ms ; dans les
 * 300 ms qui suivent la fermeture d'une infobulle, les voisines s'ouvrent sans délai.
 */
function TooltipProvider({
  delayDuration = 400,
  skipDelayDuration = 300,
  ...props
}: React.ComponentProps<typeof TooltipPrimitive.Provider>) {
  return (
    <TooltipPrimitive.Provider
      data-slot="tooltip-provider"
      delayDuration={delayDuration}
      skipDelayDuration={skipDelayDuration}
      {...props}
    />
  );
}

function Tooltip({ ...props }: React.ComponentProps<typeof TooltipPrimitive.Root>) {
  return <TooltipPrimitive.Root data-slot="tooltip" {...props} />;
}

function TooltipTrigger({ ...props }: React.ComponentProps<typeof TooltipPrimitive.Trigger>) {
  return <TooltipPrimitive.Trigger data-slot="tooltip-trigger" {...props} />;
}

/**
 * Seule l'ouverture après délai s'anime (125 ms, fondu et échelle de 0,97 depuis le déclencheur) :
 * l'ouverture au focus clavier ou juste après une voisine (`instant-open`) et la fermeture sont
 * immédiates. Masquée sur écran tactile.
 */
function TooltipContent({
  className,
  sideOffset = 4,
  children,
  ...props
}: React.ComponentProps<typeof TooltipPrimitive.Content>) {
  return (
    <TooltipPrimitive.Portal>
      <TooltipPrimitive.Content
        data-slot="tooltip-content"
        sideOffset={sideOffset}
        className={cn(
          "z-50 inline-flex w-fit max-w-xs origin-(--radix-tooltip-content-transform-origin) items-center gap-1.5 rounded-sm bg-foreground px-2 py-1 text-caption wrap-anywhere text-background [@media(hover:none)]:hidden",
          "data-[state=delayed-open]:animate-in data-[state=delayed-open]:duration-125 data-[state=delayed-open]:ease-out data-[state=delayed-open]:fade-in-0 data-[state=delayed-open]:zoom-in-97 motion-reduce:data-[state=delayed-open]:animate-none",
          className,
        )}
        {...props}
      >
        {children}
      </TooltipPrimitive.Content>
    </TooltipPrimitive.Portal>
  );
}

export { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger };
