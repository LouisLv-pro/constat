import { useEffect, useMemo, useState, type RefObject } from "react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { normaliserTableau } from "@/features/support/preuves";
import { BlocRequeteSql } from "@/features/support/BlocRequeteSql";
import { TableauAnalyse } from "@/features/support/TableauAnalyse";
import { lireAnalyse, type AnalyseLue } from "@/lib/projets";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import type { CelluleChiffre, NombreConversation } from "./chiffres";

export interface PreuveSelectionnee {
  cellule: CelluleChiffre;
  entree: NombreConversation;
}

interface Props {
  projet: string;
  preuve: PreuveSelectionnee | null;
  onFermer: () => void;
  /** Élément déclencheur (le nombre cliqué) qui reprend le focus à la fermeture. */
  retourFocus?: RefObject<HTMLElement | null>;
  /** Élément stable de repli si le déclencheur n'est plus dans la page. */
  repliFocus?: RefObject<HTMLElement | null>;
}

type EtatLecture =
  | { cle: string; etat: "pret"; analyse: AnalyseLue }
  | { cle: string; etat: "erreur"; message: string };

/**
 * Squelette de la lecture de l'analyse (spec 65) : occupe la place de la cellule retenue, de la
 * requête et du tableau replié, pour que la boîte change peu de hauteur à l'arrivée du contenu.
 */
function SqueletteAnalyse() {
  const bloc = "rounded-sm bg-canvas-soft-2 motion-safe:animate-pulse";
  return (
    <div role="status" className="grid gap-3">
      <span className="sr-only">Lecture de l'analyse...</span>
      <div aria-hidden className={classes(bloc, "h-4 w-2/3")} />
      <div aria-hidden className={classes(bloc, "h-14 rounded-md")} />
      <div aria-hidden className={classes(bloc, "h-36")} />
      <div aria-hidden className={classes(bloc, "h-64")} />
    </div>
  );
}

function texteRepere(repere: Record<string, string>): string {
  return Object.entries(repere)
    .map(([colonne, valeur]) => `${colonne} : ${valeur}`)
    .join(", ");
}

/**
 * Boîte de preuve d'un nombre retrouvé dans la conversation (spec 40) : ouvre l'analyse et sa
 * cellule en réutilisant `lireAnalyse` et `TableauAnalyse` (spec 29).
 */
export function PreuveNombre({ projet, preuve, onFermer, retourFocus, repliFocus }: Props) {
  const [selection, setSelection] = useState<{
    entree: NombreConversation;
    cellule: CelluleChiffre;
  } | null>(null);
  const celluleActive =
    preuve && selection?.entree === preuve.entree ? selection.cellule : (preuve?.cellule ?? null);
  const analyseId = celluleActive?.analyse ?? null;
  const cle = analyseId ? `${projet}/${analyseId}` : null;
  const [lecture, setLecture] = useState<EtatLecture | null>(null);

  useEffect(() => {
    if (!cle || !analyseId) return;
    let annule = false;
    lireAnalyse(projet, analyseId)
      .then((analyse) => {
        if (!annule) setLecture({ cle, etat: "pret", analyse });
      })
      .catch((e: unknown) => {
        if (!annule) setLecture({ cle, etat: "erreur", message: messageErreur(e) });
      });
    return () => {
      annule = true;
    };
  }, [cle, projet, analyseId]);

  const etatCourant = cle && lecture?.cle === cle ? lecture : null;

  const valeurCellule = useMemo(() => {
    if (!celluleActive || etatCourant?.etat !== "pret") return null;
    const tableau = normaliserTableau(etatCourant.analyse.lignes, etatCourant.analyse.colonnes);
    const indexColonne = tableau.colonnes.indexOf(celluleActive.colonne);
    const ligne = tableau.lignes[celluleActive.ligne - 1];
    if (indexColonne === -1 || !ligne) return null;
    return ligne[indexColonne] ?? null;
  }, [celluleActive, etatCourant]);

  const repere = celluleActive ? texteRepere(celluleActive.repere) : "";
  const cellules = preuve?.entree.cellules ?? [];

  return (
    <Dialog
      open={preuve !== null}
      onOpenChange={(ouvert) => {
        if (!ouvert) onFermer();
      }}
    >
      <DialogContent
        className="top-[8dvh] max-h-[84dvh] translate-y-0 overflow-y-auto overscroll-contain *:min-w-0 sm:max-w-2xl"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          const origine = retourFocus?.current;
          const utilisable = origine?.isConnected && !origine.matches(":disabled");
          (utilisable ? origine : repliFocus?.current)?.focus();
        }}
      >
        <DialogHeader>
          <DialogTitle>
            {preuve ? `Preuve du nombre ${preuve.entree.nombre}` : "Preuve du nombre"}
          </DialogTitle>
          <DialogDescription>
            {celluleActive ? (
              <>
                Analyse{" "}
                <span className="font-mono text-caption-mono text-ink">
                  {celluleActive.analyse}
                </span>
                , colonne{" "}
                <span className="font-mono text-caption-mono text-ink">
                  {celluleActive.colonne}
                </span>
                , ligne {celluleActive.ligne}
                {repere ? ` (${repere})` : ""}.
              </>
            ) : (
              "Cellule d'origine dans les analyses de la conversation."
            )}
          </DialogDescription>
        </DialogHeader>

        {cellules.length > 1 && preuve ? (
          <div
            className="flex flex-wrap items-center gap-1.5"
            aria-label="Cellules correspondantes"
          >
            {cellules.map((c, index) => {
              const active = c === celluleActive;
              const detail = texteRepere(c.repere);
              return (
                <button
                  key={`${c.analyse}-${c.colonne}-${c.ligne}-${index}`}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setSelection({ entree: preuve.entree, cellule: c })}
                  className={classes(
                    "rounded-sm border px-2 py-1 text-caption",
                    active
                      ? "border-hairline-strong bg-link-bg-soft text-link-deep"
                      : "border-hairline bg-canvas-soft text-body hover:bg-canvas-soft-2",
                    focusRing,
                  )}
                >
                  <span className="font-mono text-caption-mono">{c.analyse}</span> · {c.colonne} (l.{" "}
                  {c.ligne}
                  {detail ? `, ${detail}` : ""})
                </button>
              );
            })}
          </div>
        ) : null}

        {preuve?.entree.plusieurs ? (
          <p className="text-caption text-mute">
            Plusieurs cellules portent cette valeur dans les analyses de la conversation.
          </p>
        ) : null}

        {etatCourant === null ? (
          <SqueletteAnalyse />
        ) : etatCourant.etat === "erreur" ? (
          <p role="alert" className="text-body-sm text-error-deep">
            {etatCourant.message}
          </p>
        ) : (
          <div className="grid gap-3 *:min-w-0">
            {etatCourant.analyse.description ? (
              <p className="text-body-sm text-body">{etatCourant.analyse.description}</p>
            ) : null}

            {celluleActive ? (
              <div className="flex flex-wrap items-baseline justify-between gap-2 rounded-md border border-hairline bg-canvas-soft px-3 py-2 text-body-sm">
                <div className="grid gap-0.5">
                  <span className="text-caption text-mute">Cellule retenue</span>
                  <span className="text-body-sm text-ink">
                    <span className="font-mono text-caption-mono">{celluleActive.colonne}</span> ·
                    ligne {celluleActive.ligne}
                    {repere ? ` · ${repere}` : ""}
                  </span>
                </div>
                {valeurCellule !== null ? (
                  <span className="rounded-sm bg-link-bg-soft px-2 py-0.5 font-mono text-caption-mono text-link-deep tabular-nums">
                    {valeurCellule}
                  </span>
                ) : null}
              </div>
            ) : null}

            {etatCourant.analyse.sql ? (
              <BlocRequeteSql sql={etatCourant.analyse.sql} ouvertParDefaut />
            ) : null}

            <TableauAnalyse
              lignes={etatCourant.analyse.lignes}
              colonnes={etatCourant.analyse.colonnes}
              legende={`Résultat de l'analyse ${etatCourant.analyse.id}`}
              prouvee={
                celluleActive
                  ? { colonne: celluleActive.colonne, ligne: celluleActive.ligne }
                  : undefined
              }
            />
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
