import { Button } from "@/components/ui/button";
import type { EditionEnCours } from "./editionMessage";

interface Props {
  edition: EditionEnCours;
  onAnnuler: () => void;
}

/** Bandeau du mode modification (spec 46) : ce qui sera remplacé, et ce qui ne sera pas défait. */
export function BandeauModification({ edition, onAnnuler }: Props) {
  return (
    <div
      role="status"
      className="grid gap-1 rounded-sm border border-hairline bg-warning-soft px-3 py-2 text-body-sm text-ink"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-body-sm-strong">{edition.bandeau}</p>
        <Button type="button" variant="outline" size="sm" onClick={onAnnuler}>
          Annuler
        </Button>
      </div>
      <p className="text-caption text-body">{edition.nonDefait}</p>
    </div>
  );
}
