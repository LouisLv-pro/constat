// Spec 112 : « Mise en page » d'un onglet, les seize grilles de l'agent et leur aperçu.

import { useRef, useState, type KeyboardEvent } from "react";
import { LayoutTemplate, LoaderCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { lireTrames, type GrilleTableau } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { ApercuGrille } from "./ApercuGrille";

interface Props {
  projet: string;
  onglet: { titre: string; grille: string };
  /** Une écriture attend la file : le menu dit laquelle, et n'en accepte pas d'autre. */
  attente: string | null;
  onChoisir: (grille: GrilleTableau) => void;
}

export function MenuGrille({ projet, onglet, attente, onChoisir }: Props) {
  const [grilles, setGrilles] = useState<GrilleTableau[] | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const enLecture = useRef(false);

  // Lues dès que le bouton est approché : le menu s'ouvre rempli.
  function charger() {
    if (grilles || enLecture.current) return;
    enLecture.current = true;
    lireTrames(projet)
      .then(
        (catalogue) => {
          setGrilles(catalogue.grilles);
          setErreur(null);
        },
        (e: unknown) => setErreur(messageErreur(e)),
      )
      .finally(() => {
        enLecture.current = false;
      });
  }

  return (
    <DropdownMenu onOpenChange={(ouvert) => ouvert && charger()}>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-label={`Mise en page de l'onglet « ${onglet.titre} »`}
          aria-busy={attente !== null}
          onPointerEnter={charger}
          onFocus={charger}
        >
          {attente === null ? (
            <LayoutTemplate aria-hidden />
          ) : (
            <LoaderCircle aria-hidden className="motion-safe:animate-spin" />
          )}
          <span className="hidden @md:inline">Mise en page</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        onKeyDown={allerACote}
        className="w-auto max-w-[calc(100vw-1rem)] dark:border dark:border-hairline"
      >
        {attente === null ? null : (
          <p className="max-w-sm px-1.5 py-1 text-body-sm text-ink">{attente}</p>
        )}
        {grilles ? (
          <DropdownMenuRadioGroup
            aria-label="Mises en page"
            value={onglet.grille}
            onValueChange={(id) => {
              const grille = grilles.find((g) => g.id === id);
              if (grille && id !== onglet.grille) onChoisir(grille);
            }}
            // En colonnes : la flèche du bas descend la première, puis la seconde.
            className="grid sm:grid-flow-col sm:grid-rows-8"
          >
            {grilles.map((grille) => (
              <DropdownMenuRadioItem
                key={grille.id}
                value={grille.id}
                disabled={attente !== null}
                className="gap-2.5"
              >
                <span className="h-10 w-16 shrink-0 rounded-xs bg-canvas-soft p-0.5">
                  <ApercuGrille grille={grille} decorative className="size-full" />
                </span>
                {grille.nom}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        ) : erreur !== null ? (
          <p role="alert" className="max-w-sm px-1.5 py-1 text-body-sm text-error-deep">
            {erreur}
          </p>
        ) : (
          <p className="px-1.5 py-1 text-caption text-mute">Lecture des mises en page…</p>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Flèches de gauche et de droite : la mise en page d'à côté, quand le menu a deux colonnes. */
function allerACote(event: KeyboardEvent<HTMLElement>) {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  const actif = document.activeElement;
  const choix = [...event.currentTarget.querySelectorAll<HTMLElement>('[role="menuitemradio"]')];
  const place = actif?.getBoundingClientRect();
  if (!place || !choix.some((c) => c === actif)) return;
  event.preventDefault();
  const droite = event.key === "ArrowRight";
  choix
    .find((c) => {
      const { left, top } = c.getBoundingClientRect();
      return Math.abs(top - place.top) < 2 && (droite ? left > place.left : left < place.left);
    })
    ?.focus();
}
