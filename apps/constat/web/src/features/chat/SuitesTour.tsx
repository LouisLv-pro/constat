import { Button } from "@/components/ui/button";
import type { Suite } from "./suggestions";

interface Props {
  suites: Suite[];
  /** Un brouillon est tapé : les suites s'effacent mais gardent leur place (spec 106). */
  masquees?: boolean;
  onChoisir: (suite: Suite) => void;
}

/** Suites proposées sous la dernière réponse (spec 44) : boutons discrets, rien n'est envoyé. */
export function SuitesTour({ suites, masquees = false, onChoisir }: Props) {
  if (suites.length === 0) return null;
  return (
    <li
      inert={masquees}
      aria-hidden={masquees || undefined}
      className={masquees ? "invisible" : undefined}
    >
      <ul aria-label="Suites possibles" className="flex flex-wrap gap-2">
        {suites.map((suite) => (
          <li key={suite.action}>
            <Button type="button" variant="outline" size="sm" onClick={() => onChoisir(suite)}>
              {suite.libelle}
            </Button>
          </li>
        ))}
      </ul>
    </li>
  );
}
