import { useEffect, useState } from "react";
import { Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import { suggererQuestions, type Suggestion } from "@/lib/projets";
import { focusRing } from "@/lib/ui";
import type { EtatVide } from "./suggestions";

/**
 * Questions de départ du projet (spec 44), lues une fois à l'ouverture d'une conversation vide.
 * Aucune n'est proposée tant que `active` est faux ; une lecture en échec laisse la liste vide.
 */
export function usePropositions(projet: string, active: boolean): Suggestion[] {
  const [lues, setLues] = useState<{ projet: string; propositions: Suggestion[] } | null>(null);
  useEffect(() => {
    if (!active) return;
    let annule = false;
    suggererQuestions(projet)
      .then((propositions) => {
        if (!annule) setLues({ projet, propositions });
      })
      .catch(() => {
        if (!annule) setLues({ projet, propositions: [] });
      });
    return () => {
      annule = true;
    };
  }, [projet, active]);
  return active && lues?.projet === projet ? lues.propositions : [];
}

interface Props {
  etat: EtatVide;
  /** Un clic insère le texte dans la saisie : l'utilisateur corrige et valide. */
  onChoisir: (texte: string) => void;
  /** Ouvre le choix de fichiers du dépôt de sources. */
  onDeposer: () => void;
}

/** État vide d'une conversation : invitation au dépôt, questions proposées, ou phrase simple. */
export function EtatVideConversation({ etat, onChoisir, onDeposer }: Props) {
  if (etat.mode === "sans_source") {
    return (
      <li className="grid justify-items-start gap-2">
        <p className="text-body-sm text-mute">{etat.message}</p>
        <Button type="button" variant="outline" size="sm" onClick={onDeposer}>
          <Upload aria-hidden />
          Ajouter une source
        </Button>
      </li>
    );
  }
  if (etat.mode === "propositions") {
    return (
      <li className="grid gap-2">
        <p id="titre-questions-proposees" className="text-body-sm text-mute">
          Questions proposées : un clic les place dans la saisie.
        </p>
        <ul aria-labelledby="titre-questions-proposees" className="flex flex-wrap gap-2">
          {etat.propositions.map((proposition) => (
            <li key={proposition.texte}>
              <button
                type="button"
                onClick={() => onChoisir(proposition.texte)}
                // Le texte vient du code de l'agent mais porte des libellés de colonnes : du texte.
                className={`rounded-sm border border-hairline bg-canvas px-3 py-1.5 text-left text-body-sm text-ink hover:bg-canvas-soft-2 ${focusRing}`}
              >
                {proposition.texte}
              </button>
            </li>
          ))}
        </ul>
      </li>
    );
  }
  return (
    <li className="text-body-sm text-mute">
      Pose une question sur les sources du projet, ou demande un support.
    </li>
  );
}
