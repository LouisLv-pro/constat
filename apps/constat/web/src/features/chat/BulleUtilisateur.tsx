import type { Ref } from "react";
import { Pencil } from "lucide-react";
import { classes, focusRing } from "@/lib/ui";
import type { PieceJointe } from "./pieces";
import { ListePieces } from "./PucesPieces";

interface Props {
  id: string | undefined;
  texte: string;
  /** Pièces jointes au message (spec 91). */
  pieces: PieceJointe[];
  /** La pièce a été supprimée du projet depuis : sa puce est grisée. */
  estAbsente: (piece: PieceJointe) => boolean;
  /** Ancre du défilement : le dernier message de l'utilisateur. */
  reference?: Ref<HTMLLIElement>;
  /** « Modifier » est disponible (hors tour, hors validation, fil non archivé). */
  modifiable: boolean;
  /** Ce message est celui qu'on modifie. */
  enModification: boolean;
  onModifier: (id: string, texte: string) => void;
}

/** Message de l'utilisateur. Son texte est rendu en texte brut, jamais interprété. */
export function BulleUtilisateur({
  id,
  texte,
  pieces,
  estAbsente,
  reference,
  modifiable,
  enModification,
  onModifier,
}: Props) {
  return (
    <li
      ref={reference}
      className={classes(
        "group/bulle flex min-w-0 items-start justify-self-end gap-1",
        enModification && "opacity-70",
      )}
    >
      {modifiable && id ? (
        <button
          type="button"
          aria-label="Modifier ce message"
          onClick={() => onModifier(id, texte)}
          className={classes(
            "mt-1.5 flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-caption text-mute opacity-0 transition-appui hover:text-ink focus-visible:opacity-100 group-hover/bulle:opacity-100 group-focus-within/bulle:opacity-100 motion-reduce:transition-none",
            focusRing,
          )}
        >
          <Pencil aria-hidden className="size-3" />
          Modifier
        </button>
      ) : null}
      <div className="grid min-w-0 justify-items-end gap-1">
        <ListePieces pieces={pieces} estAbsente={estAbsente} className="justify-end" />
        <span className="min-w-0 rounded-md bg-canvas-soft-2 px-3 py-2 text-body-md wrap-anywhere whitespace-pre-wrap">
          {texte}
        </span>
      </div>
    </li>
  );
}
