import * as React from "react";
import { cn } from "cn";
import { ChevronDownIcon, ChevronLeftIcon, ChevronRightIcon } from "lucide-react";
import { DayPicker, getDefaultClassNames, type DayButton } from "react-day-picker";
import { buttonVariants } from "@/components/ui/button";

const ICONES = { left: ChevronLeftIcon, right: ChevronRightIcon, up: null, down: null } as const;

// Un seul token de texte par élément passé à `cn` : tailwind-merge prend une taille et une couleur
// de DESIGN.md pour deux couleurs. Les tailles sont donc posées sur un parent.
function Calendar({
  className,
  classNames,
  showOutsideDays = true,
  components,
  ...props
}: React.ComponentProps<typeof DayPicker>) {
  const defauts = getDefaultClassNames();
  const bouton = cn(
    buttonVariants({ variant: "ghost", size: "icon-sm" }),
    "aria-disabled:opacity-50",
  );
  return (
    <DayPicker
      showOutsideDays={showOutsideDays}
      className={cn("group/calendar w-fit text-body-sm", className)}
      classNames={{
        root: cn("w-fit", defauts.root),
        months: cn("relative flex flex-col gap-4", defauts.months),
        month: cn("flex w-full flex-col gap-2", defauts.month),
        nav: cn("absolute inset-x-0 top-0 flex w-full items-center justify-between", defauts.nav),
        button_previous: cn(bouton, defauts.button_previous),
        button_next: cn(bouton, defauts.button_next),
        month_caption: cn(
          "flex h-7 w-full items-center justify-center px-7",
          defauts.month_caption,
        ),
        dropdowns: cn(
          "flex h-7 w-full items-center justify-center gap-1.5 font-medium",
          defauts.dropdowns,
        ),
        // Le `select` natif couvre son libellé : l'anneau de focus se pose sur leur parent.
        dropdown_root: cn(
          "relative rounded-sm px-1 hover:bg-muted has-focus-visible:ring-3 has-focus-visible:ring-ring/50",
          defauts.dropdown_root,
        ),
        dropdown: cn("absolute inset-0 cursor-pointer opacity-0", defauts.dropdown),
        caption_label: cn(
          "flex items-center gap-1 font-medium select-none [&>svg]:size-3.5 [&>svg]:text-mute",
          defauts.caption_label,
        ),
        month_grid: cn("w-full border-collapse", defauts.month_grid),
        weekdays: cn("flex", defauts.weekdays),
        weekday: cn("flex-1 font-normal text-mute select-none", defauts.weekday),
        week: cn("mt-1 flex w-full", defauts.week),
        day: cn("group/day relative size-8 p-0 text-center select-none", defauts.day),
        range_start: cn("rounded-l-sm bg-muted", defauts.range_start),
        range_middle: cn("bg-muted", defauts.range_middle),
        range_end: cn("rounded-r-sm bg-muted", defauts.range_end),
        today: cn("font-semibold", defauts.today),
        outside: cn("text-mute", defauts.outside),
        disabled: cn("text-mute opacity-50", defauts.disabled),
        hidden: cn("invisible", defauts.hidden),
        ...classNames,
      }}
      components={{
        Chevron: ({ className: classe, orientation = "down" }) => {
          const Icone = ICONES[orientation] ?? ChevronDownIcon;
          return <Icone aria-hidden className={cn("size-4", classe)} />;
        },
        DayButton: CalendarDayButton,
        ...components,
      }}
      {...props}
    />
  );
}

function CalendarDayButton({
  className,
  day: _jour,
  modifiers,
  ...props
}: React.ComponentProps<typeof DayButton>) {
  const ref = React.useRef<HTMLButtonElement>(null);
  React.useEffect(() => {
    if (modifiers.focused) ref.current?.focus();
  }, [modifiers.focused]);
  return (
    // Son nom accessible (la date entière) vient de la bibliothèque, dans `props`.
    <button
      ref={ref}
      type="button"
      data-milieu={modifiers.range_middle}
      data-bout={modifiers.range_start || modifiers.range_end}
      className={cn(
        buttonVariants({ variant: "ghost", size: "icon" }),
        "font-normal tabular-nums data-[bout=true]:bg-primary data-[bout=true]:text-primary-foreground data-[milieu=true]:rounded-none",
        className,
      )}
      {...props}
    />
  );
}

export { Calendar };
