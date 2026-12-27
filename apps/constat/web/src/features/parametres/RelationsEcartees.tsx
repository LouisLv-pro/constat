import { ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { Relation } from "@/lib/projets";
import { classes, focusRing } from "@/lib/ui";

interface Props {
  relations: Relation[];
  occupe: boolean;
  onRetablir: (relation: Relation) => void;
}

/** Relations écartées d'une source (spec 107) : repliées, et chacune redevient proposée. */
export function RelationsEcartees({ relations, occupe, onRetablir }: Props) {
  return (
    <Collapsible>
      <CollapsibleTrigger
        className={classes(
          "group flex items-center gap-1 rounded-sm py-1 text-caption text-mute hover:text-ink",
          focusRing,
        )}
      >
        <ChevronRight
          aria-hidden
          className="size-3.5 shrink-0 transition-transform duration-200 ease-out group-data-[state=open]:rotate-90 motion-reduce:transition-none"
        />
        {relations.length > 1 ? `${relations.length} relations écartées` : "1 relation écartée"}
      </CollapsibleTrigger>
      <CollapsibleContent anime>
        <ul aria-label="Relations écartées" className="grid gap-1">
          {relations.map((r) => (
            <li key={`${r.de}>${r.vers}`} className="flex flex-wrap items-center gap-2">
              <span className="text-body-sm text-ink">
                {r.de} → {r.vers} ({r.cardinalite})
              </span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                disabled={occupe}
                onClick={() => onRetablir(r)}
              >
                Rétablir
              </Button>
            </li>
          ))}
        </ul>
      </CollapsibleContent>
    </Collapsible>
  );
}
