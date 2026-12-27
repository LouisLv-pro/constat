// Spec 43 : boîte modale accessible de la palette de commandes (⌘K / Ctrl+K).
// Utilise les primitives shadcn présentes (`Dialog`), sans installer de dépendance.
// Tout texte listé (projets, conversations, supports, skills…) est rendu en texte brut.
import { useEffect, useId, useMemo, useRef, type KeyboardEvent } from "react";
import { Search, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { classes, focusRing } from "@/lib/ui";
import { grouperPalette, rechercherPalette, type EntreePalette } from "./palette";
import { formaterRaccourci } from "./raccourcis";

interface Props {
  open: boolean;
  requete: string;
  indexActif: number;
  entrees: readonly EntreePalette[];
  recents: readonly string[];
  mac: boolean;
  onSaisir: (requete: string) => void;
  onDeplacer: (delta: 1 | -1, total: number) => void;
  onChoisirIndex: (index: number, total: number) => void;
  onValider: (ordreAffiche: readonly EntreePalette[], index?: number) => void;
  onFermer: () => void;
  /** La boîte est démontée et ne retient plus le focus : la commande choisie peut partir. */
  onDemontee?: () => void;
}

export function BoitePalette({
  open,
  requete,
  indexActif,
  entrees,
  recents,
  mac,
  onSaisir,
  onDeplacer,
  onChoisirIndex,
  onValider,
  onFermer,
  onDemontee,
}: Props) {
  const idBase = useId();
  const idListe = `${idBase}-liste`;
  const champRef = useRef<HTMLInputElement>(null);

  const vide = requete.trim() === "";
  const resultats = useMemo(
    () => rechercherPalette(entrees, requete, recents),
    [entrees, requete, recents],
  );
  const groupes = useMemo(
    () => grouperPalette(resultats, { vide, recents }),
    [resultats, vide, recents],
  );
  const ordreAffiche = useMemo(() => groupes.flatMap((g) => g.entrees), [groupes]);

  const courant = ordreAffiche.length > 0 ? Math.min(indexActif, ordreAffiche.length - 1) : -1;
  const optionActive = courant >= 0 ? ordreAffiche[courant] : undefined;
  const idOption = (index: number) => `${idBase}-opt-${index}`;

  useEffect(() => {
    if (!open || courant < 0) return;
    document.getElementById(`${idBase}-opt-${courant}`)?.scrollIntoView({ block: "nearest" });
  }, [open, courant, idBase]);

  function surTouche(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      onDeplacer(1, ordreAffiche.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      onDeplacer(-1, ordreAffiche.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      onValider(ordreAffiche);
    } else if (event.key === "Escape") {
      event.preventDefault();
      onFermer();
    }
  }

  const texteCompte =
    ordreAffiche.length === 0
      ? "Aucun résultat"
      : ordreAffiche.length === 1
        ? "1 résultat"
        : `${ordreAffiche.length} résultats`;
  const texteAnnonce = optionActive ? `${texteCompte}, ${optionActive.libelle}` : texteCompte;

  let indexGlobal = 0;

  return (
    <Dialog
      open={open}
      onOpenChange={(suivant) => {
        if (!suivant) onFermer();
      }}
    >
      <DialogContent
        sansAnimation
        showCloseButton={false}
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          champRef.current?.focus();
        }}
        onCloseAutoFocus={(event) => {
          // Le contrôleur de la palette gère le retour du focus (Échap rend le focus, Entrée le
          // laisse à la commande lancée).
          event.preventDefault();
          onDemontee?.();
        }}
        className="top-[18%] translate-y-0 gap-0 overflow-hidden border border-hairline bg-canvas p-0 shadow-level-5 sm:max-w-xl"
      >
        <DialogTitle className="sr-only">Palette de commandes</DialogTitle>
        <DialogDescription className="sr-only">
          Recherche une commande, un objet du projet ouvert ou un autre projet. Utilise les flèches
          pour choisir, Entrée pour ouvrir et Échap pour fermer.
        </DialogDescription>

        <div className="flex items-center gap-2 border-b border-hairline px-3 py-2">
          <Search aria-hidden className="size-4 shrink-0 text-mute" />
          <input
            ref={champRef}
            type="text"
            value={requete}
            onChange={(event) => onSaisir(event.target.value)}
            onKeyDown={surTouche}
            role="combobox"
            aria-expanded={open}
            aria-controls={idListe}
            aria-autocomplete="list"
            aria-activedescendant={optionActive ? idOption(courant) : undefined}
            aria-label="Rechercher une commande ou un objet"
            placeholder="Rechercher une commande, un support, un projet…"
            autoComplete="off"
            spellCheck={false}
            className="min-w-0 flex-1 bg-transparent py-1 text-body-sm text-ink outline-none placeholder:text-mute"
          />
          <Button
            type="button"
            variant="ghost"
            size="icon-xs"
            onClick={onFermer}
            aria-label="Fermer la palette"
          >
            <X aria-hidden />
          </Button>
        </div>

        <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
          {open ? texteAnnonce : ""}
        </div>

        <div
          id={idListe}
          role="listbox"
          aria-label="Résultats de la palette"
          className="max-h-96 overflow-y-auto p-1.5"
        >
          {ordreAffiche.length === 0 ? (
            <p className="px-3 py-6 text-center text-body-sm text-mute">
              Aucun résultat pour « {requete.trim()} ».
            </p>
          ) : (
            groupes.map((groupe, indiceGroupe) => {
              const idTitreGroupe = `${idBase}-grp-${indiceGroupe}`;
              return (
                <div
                  key={groupe.titre}
                  role="group"
                  aria-labelledby={idTitreGroupe}
                  className="mb-1.5 last:mb-0"
                >
                  <p id={idTitreGroupe} className="px-2 py-1 text-caption text-mute">
                    {groupe.titre}
                  </p>
                  <div className="grid gap-0.5">
                    {groupe.entrees.map((entree) => {
                      const rang = indexGlobal;
                      indexGlobal += 1;
                      const estActive = rang === courant;
                      return (
                        <div
                          key={entree.id}
                          id={idOption(rang)}
                          role="option"
                          aria-selected={estActive}
                          onMouseEnter={() => onChoisirIndex(rang, ordreAffiche.length)}
                          onMouseDown={(event) => {
                            event.preventDefault();
                            onValider(ordreAffiche, rang);
                          }}
                          className={classes(
                            "flex cursor-pointer items-center justify-between gap-3 rounded-sm px-2.5 py-1.5 text-body-sm",
                            focusRing,
                            estActive ? "bg-canvas-soft-2 text-ink" : "text-body",
                          )}
                        >
                          <span className="flex min-w-0 flex-1 items-baseline gap-2">
                            <span className="truncate text-ink">{entree.libelle}</span>
                            <span className="shrink-0 text-caption text-mute">{entree.groupe}</span>
                          </span>
                          {entree.raccourci ? (
                            <kbd className="shrink-0 rounded-xs border border-hairline bg-canvas-soft px-1.5 py-0.5 font-mono text-caption-mono text-mute">
                              {formaterRaccourci(entree.raccourci, mac)}
                            </kbd>
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                </div>
              );
            })
          )}
        </div>

        <footer className="flex items-center justify-between gap-2 border-t border-hairline bg-canvas-soft px-3 py-1.5 text-caption text-mute">
          <span>↑↓ choisir · Entrée ouvrir · Échap fermer</span>
          <span className="tabular-nums">{texteCompte}</span>
        </footer>
      </DialogContent>
    </Dialog>
  );
}
