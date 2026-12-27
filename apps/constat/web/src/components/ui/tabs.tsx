import * as React from "react";
import { cn } from "cn";
import { Tabs as TabsPrimitive } from "radix-ui";

function Tabs({ className, ...props }: React.ComponentProps<typeof TabsPrimitive.Root>) {
  return (
    <TabsPrimitive.Root data-slot="tabs" className={cn("flex flex-col", className)} {...props} />
  );
}

/** Rangée d'onglets : trop large, elle défile de côté, l'anneau de focus garde sa place. */
function TabsList({ className, ...props }: React.ComponentProps<typeof TabsPrimitive.List>) {
  return (
    <TabsPrimitive.List
      data-slot="tabs-list"
      className={cn(
        "flex shrink-0 items-center gap-1 overflow-x-auto overscroll-x-contain bg-canvas-soft px-3 py-1.5",
        className,
      )}
      {...props}
    />
  );
}

// Même aspect que les onglets d'un support. Pas de classe de texte et de couleur dans le même `cn` :
// tailwind-merge prend `text-body-sm-strong` pour une couleur et l'ôte.
function TabsTrigger({
  className,
  children,
  ...props
}: React.ComponentProps<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      data-slot="tabs-trigger"
      className={cn(
        "shrink-0 rounded-sm px-2.5 py-1 whitespace-nowrap text-body outline-none hover:text-ink focus-visible:ring-3 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 data-[state=active]:bg-canvas data-[state=active]:text-ink data-[state=active]:shadow-level-1",
        className,
      )}
      {...props}
    >
      <span className="text-body-sm-strong">{children}</span>
    </TabsPrimitive.Trigger>
  );
}

function TabsContent({ className, ...props }: React.ComponentProps<typeof TabsPrimitive.Content>) {
  return (
    <TabsPrimitive.Content
      data-slot="tabs-content"
      className={cn("outline-none", className)}
      {...props}
    />
  );
}

export { Tabs, TabsContent, TabsList, TabsTrigger };
