import type { ReactNode } from "react";
import { DropdownMenu } from "radix-ui";
import { MoreHorizontal } from "lucide-react";
import { Button } from "@/components/ui/button";
import { DropdownMenuContent } from "@/components/ui/dropdown-menu";
import { useActionApresMenu } from "@/components/useActionApresMenu";
import { classes, focusRing } from "@/lib/ui";

export interface ItemMenuEnTete {
  id: string;
  libelle: string;
  icone: ReactNode;
  disabled?: boolean;
  onSelect: () => void;
}

/** Largeur des menus de l'en-tête : celle du contenu, pas celle du bouton. */
export const CLASSE_MENU = "w-auto min-w-56";
export const CLASSE_ITEM_MENU = classes(
  "flex w-full cursor-pointer items-center gap-2 rounded-sm px-2 py-1.5 text-left text-body-sm outline-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50 data-[highlighted]:bg-canvas-soft-2",
  focusRing,
);

/** Menu « … » de l'en-tête du support quand le panneau est étroit (spec 49), tout au clavier. */
export function MenuActionsEnTete({
  items,
  disabled = false,
}: {
  items: ItemMenuEnTete[];
  disabled?: boolean;
}) {
  const { declencheur, apres, surFermeture } = useActionApresMenu();
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button
          ref={declencheur}
          type="button"
          variant="outline"
          size="icon-sm"
          aria-label="Plus d'actions"
          disabled={disabled}
        >
          <MoreHorizontal aria-hidden />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenuContent align="end" className={CLASSE_MENU} onCloseAutoFocus={surFermeture}>
        {items.map((item) => (
          <DropdownMenu.Item
            key={item.id}
            disabled={item.disabled}
            onSelect={() => apres(item.onSelect)}
            className={CLASSE_ITEM_MENU}
          >
            {item.icone}
            <span>{item.libelle}</span>
          </DropdownMenu.Item>
        ))}
      </DropdownMenuContent>
    </DropdownMenu.Root>
  );
}
