import { useRef } from "react";
import { FileText, Paperclip, Table2, X } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import { LIBELLE_REFUS } from "@/lib/depotPartout";
import { classes } from "@/lib/ui";
import type { PieceJointe, Puce } from "./pieces";

const PUCE =
  "flex max-w-full min-w-0 flex-wrap items-center gap-1.5 rounded-sm border bg-canvas px-2 py-1 text-body-sm text-ink";

function Icone({ nature }: { nature: Puce["destination"] }) {
  const Forme = nature === "source" ? Table2 : FileText;
  return <Forme aria-hidden className="size-3.5 shrink-0 text-mute" />;
}

/** Puces pas encore envoyées (spec 91) ou en dépôt dans la file (spec 107) : destination, refus,
 * feuilles, retrait. */
export function PucesPieces({
  puces,
  sourcesLiees,
  onRetirer,
  onFeuille,
  libelle = "Pièces jointes",
  className = "px-3 pt-3",
}: {
  puces: readonly Puce[];
  libelle?: string;
  className?: string;
  /** Tables liées à un fichier du poste (spec 90) : les remplacer retire ce lien. */
  sourcesLiees?: readonly string[];
  onRetirer: (cle: number) => void;
  onFeuille: (cle: number, feuille: string) => void;
}) {
  if (puces.length === 0) return null;
  return (
    <ul aria-label={libelle} className={classes("flex flex-wrap items-start gap-2", className)}>
      {puces.map((puce) => {
        const erreur = puce.destination === "refuse" ? LIBELLE_REFUS : puce.erreur;
        return (
          <li
            key={puce.cle}
            className={classes(
              PUCE,
              "animate-in duration-150 ease-out fade-in-0 zoom-in-95 motion-reduce:animate-none",
              erreur === null ? "border-hairline" : "border-error-deep",
            )}
          >
            <Icone nature={puce.destination} />
            <span className="min-w-0 truncate">{puce.fichier.name}</span>{" "}
            {puce.destination === "refuse" ? null : (
              <span className="text-caption text-mute">
                {puce.destination}
                {puce.feuille ? `, feuille ${puce.feuille}` : ""}
              </span>
            )}{" "}
            {puce.remplace ? (
              <span className="text-caption text-mute">
                remplace la source {puce.remplace}
                {sourcesLiees?.includes(puce.remplace)
                  ? ", son lien avec le fichier du poste sera retiré"
                  : ""}
              </span>
            ) : null}
            {puce.enDepot ? (
              <span role="status" className="text-caption text-mute">
                dépôt en cours…
              </span>
            ) : null}
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              aria-label={`Retirer ${puce.fichier.name}`}
              onClick={() => onRetirer(puce.cle)}
              className="-my-1 -mr-1 size-6"
            >
              <X aria-hidden />
            </Button>
            {erreur !== null ? (
              <span role="alert" className="w-full text-caption break-words text-error-deep">
                {erreur}
              </span>
            ) : null}
            {puce.feuilles ? (
              <span className="flex w-full flex-wrap items-center gap-1">
                <span className="text-caption text-mute">Quelle feuille ?</span>
                {puce.feuilles.map((f) => (
                  <Button
                    key={f.nom}
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => onFeuille(puce.cle, f.nom)}
                  >
                    {f.nom}
                  </Button>
                ))}
              </span>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

/** Pièces d'un message déjà écrit (bulle, file, modification) : elles ne se retirent pas. */
export function ListePieces({
  pieces,
  estAbsente,
  className,
}: {
  pieces: readonly PieceJointe[];
  estAbsente?: (piece: PieceJointe) => boolean;
  className?: string;
}) {
  if (pieces.length === 0) return null;
  return (
    <ul aria-label="Pièces du message" className={classes("flex flex-wrap gap-1", className)}>
      {pieces.map((piece) => {
        const absente = estAbsente?.(piece) === true;
        return (
          <li
            key={`${piece.nature}-${piece.id}-${piece.nom}`}
            className={classes(PUCE, "border-hairline", absente && "text-mute opacity-60")}
          >
            <Icone nature={piece.nature} />
            <span className="min-w-0 truncate">{piece.nom}</span>
            {absente ? <span className="sr-only">, supprimé du projet</span> : null}
          </li>
        );
      })}
    </ul>
  );
}

/** Trombone de la barre d'actions : son propre champ fichier, qui joint sans déposer. */
export function BoutonJoindre({
  onJoindre,
  disabled,
}: {
  onJoindre: (fichiers: File[]) => void;
  disabled?: boolean;
}) {
  const champ = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        ref={champ}
        type="file"
        multiple
        hidden
        tabIndex={-1}
        aria-label="Choisir des fichiers à joindre au message"
        onChange={(event) => {
          const fichiers = [...(event.target.files ?? [])];
          event.target.value = "";
          if (fichiers.length > 0) onJoindre(fichiers);
        }}
      />
      <Infobulle libelle="Joindre un fichier">
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Joindre un fichier"
          disabled={disabled}
          onClick={() => champ.current?.click()}
        >
          <Paperclip aria-hidden />
        </Button>
      </Infobulle>
    </>
  );
}
