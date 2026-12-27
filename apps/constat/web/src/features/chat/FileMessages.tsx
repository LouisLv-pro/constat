import { useState, type KeyboardEvent, type ReactNode } from "react";
import { Pencil, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { EntreeFile } from "./file";
import { texteDesPuces, texteParDefaut } from "./pieces";
import { ListePieces } from "./PucesPieces";
import { lignesSaisie } from "./saisie";

interface Props {
  file: readonly EntreeFile[];
  /** Id du message en cours de modification : la file avance sans que l'édition change de message. */
  enEdition: string | null;
  onEdition: (id: string | null) => void;
  onModifier: (index: number, texte: string) => void;
  onSupprimer: (index: number) => void;
  /** Pièces d'une entrée pas encore déposées (spec 107) : montées tant qu'elle les attend. */
  depot: (entree: EntreeFile) => ReactNode;
}

/** File des messages en attente (spec 09), au-dessus de la saisie : chacun se modifie et se supprime. */
export function FileMessages({
  file,
  enEdition,
  onEdition,
  onModifier,
  onSupprimer,
  depot,
}: Props) {
  const [texte, setTexte] = useState("");
  if (file.length === 0) return null;

  function valider() {
    const index = file.findIndex((entree) => entree.id === enEdition);
    const entree = file[index];
    if (!entree) return;
    // Un message vidé quitte la file : un tour vide ne part pas. Avec des pièces, il les nomme.
    if (texte.trim() !== "") onModifier(index, texte);
    else if (entree.puces) onModifier(index, texteDesPuces(entree.puces));
    else if (entree.pieces.length > 0) onModifier(index, texteParDefaut(entree.pieces));
    else onSupprimer(index);
    onEdition(null);
  }

  function surTouche(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      valider();
    } else if (event.key === "Escape") {
      event.preventDefault();
      onEdition(null);
    }
  }

  return (
    <section aria-label="File de messages" className="grid gap-1">
      <p className="text-caption text-mute">
        {file.length === 1 ? "1 message en attente" : `${file.length} messages en attente`}
      </p>
      <ol className="grid gap-1">
        {file.map((entree, index) => {
          const { id, texte: message, pieces } = entree;
          return (
            <li
              key={id}
              className="grid gap-1 rounded-md border border-hairline bg-canvas-soft px-3 py-1.5"
            >
              <div className="flex items-start gap-2">
                {enEdition === id ? (
                  <>
                    <Textarea
                      autoFocus
                      aria-label={`Modifier le message ${index + 1} de la file`}
                      value={texte}
                      rows={lignesSaisie(texte)}
                      onChange={(event) => setTexte(event.target.value)}
                      onKeyDown={surTouche}
                      // De 1 à 8 lignes affichées, marges et bordure comprises, comme la saisie.
                      className="field-sizing-content max-h-[calc(8lh+--spacing(2)+2px)] min-h-0 flex-1 resize-none overflow-y-auto py-1 text-body-sm"
                    />
                    <Button type="button" size="sm" onClick={valider}>
                      Enregistrer
                    </Button>
                    <Button type="button" size="sm" variant="ghost" onClick={() => onEdition(null)}>
                      Annuler
                    </Button>
                  </>
                ) : (
                  <>
                    <div className="grid min-w-0 flex-1 gap-1 py-0.5">
                      <span className="min-w-0 text-body-sm wrap-anywhere whitespace-pre-wrap text-ink">
                        {message}
                      </span>
                      <ListePieces pieces={pieces} />
                    </div>
                    <Button
                      type="button"
                      size="icon-sm"
                      variant="ghost"
                      aria-label={`Modifier le message ${index + 1} de la file`}
                      onClick={() => {
                        setTexte(message);
                        onEdition(id ?? null);
                      }}
                    >
                      <Pencil aria-hidden />
                    </Button>
                    <Button
                      type="button"
                      size="icon-sm"
                      variant="ghost"
                      aria-label={`Supprimer le message ${index + 1} de la file`}
                      onClick={() => onSupprimer(index)}
                    >
                      <Trash2 aria-hidden />
                    </Button>
                  </>
                )}
              </div>
              {/* Hors du texte : le modifier ne démonte pas un dépôt en cours. */}
              {entree.puces ? depot(entree) : null}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
