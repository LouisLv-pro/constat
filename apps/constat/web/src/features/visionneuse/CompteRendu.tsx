// Vue « Compte rendu » d'un support (spec 93) : ses pages A4 l'une sous l'autre, à la largeur du
// panneau. La pagination vient de Python ; le choix « Une page » ou « Toutes les pages » est un
// affichage, il ne publie rien.

import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { PageCompteRendu } from "./composants/PageCompteRendu";
import { PAGE } from "./miseEnPage";
import { chargerPolices, policesDeMarque } from "./polices";
import { logoAffichable, variablesDeMarque } from "./theme";
import type { CompteRendu as TypeCompteRendu, Pagination, Support } from "./types";

export type ChoixPages = keyof TypeCompteRendu;

/** « 1 page », « 3 pages ». */
export function nombreDePages(pagination: Pagination): string {
  const n = pagination.pages.length;
  return `${n} page${n > 1 ? "s" : ""}`;
}

/**
 * Les paginations à proposer : celle de la demande d'abord, puis « Une page » et « Toutes les
 * pages » si elles en diffèrent. Une seule : rien à choisir.
 */
export function choixDePages(compteRendu: TypeCompteRendu): { cle: ChoixPages; libelle: string }[] {
  const meme = (a: Pagination, b: Pagination) =>
    a.pages.length === b.pages.length && a.hors_page.length === b.hors_page.length;
  const { demandee, une_page, toutes } = compteRendu;
  if (meme(une_page, toutes)) return [];
  const choix: { cle: ChoixPages; libelle: string }[] = [{ cle: "une_page", libelle: "Une page" }];
  if (!meme(demandee, une_page) && !meme(demandee, toutes)) {
    choix.push({ cle: "demandee", libelle: nombreDePages(demandee) });
  }
  choix.push({ cle: "toutes", libelle: "Toutes les pages" });
  return choix;
}

/** Largeur du panneau, bornée : une page n'est jamais agrandie au-delà de sa taille imprimée. */
function useFacteur() {
  const ref = useRef<HTMLDivElement>(null);
  const [largeur, setLargeur] = useState(0);
  useEffect(() => {
    const cible = ref.current;
    if (!cible) return;
    const observateur = new ResizeObserver(([entree]) => {
      if (entree) setLargeur(entree.contentRect.width);
    });
    observateur.observe(cible);
    return () => observateur.disconnect();
  }, []);
  return { ref, facteur: Math.min(1, (largeur || PAGE.largeur * PAGE.impression) / PAGE.largeur) };
}

export function CompteRendu({
  support,
  logo,
  choix,
  onChoix,
}: {
  support: Support & { compte_rendu: TypeCompteRendu };
  logo: string | null;
  choix: ChoixPages;
  onChoix: (choix: ChoixPages) => void;
}) {
  const variables = useMemo(() => variablesDeMarque(support.marque), [support.marque]);
  const { ref, facteur } = useFacteur();
  useEffect(() => {
    void chargerPolices(policesDeMarque(support.marque));
  }, [support.marque]);

  const pagination = support.compte_rendu[choix];
  const possibles = choixDePages(support.compte_rendu);
  // La pagination demandée peut être celle d'un des deux autres boutons : il est alors enfoncé.
  const enfonce = (cle: ChoixPages) =>
    cle === choix ||
    (choix === "demandee" &&
      !possibles.some((p) => p.cle === "demandee") &&
      support.compte_rendu[cle].pages.length === pagination.pages.length &&
      support.compte_rendu[cle].hors_page.length === pagination.hors_page.length);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        <span className="text-body-sm text-muted-foreground" aria-live="polite">
          {nombreDePages(pagination)} A4
        </span>
        {possibles.length > 0 ? (
          <div role="group" aria-label="Pages du compte rendu" className="flex gap-1">
            {possibles.map(({ cle, libelle }) => (
              <Button
                key={cle}
                type="button"
                size="sm"
                variant={enfonce(cle) ? "secondary" : "ghost"}
                aria-pressed={enfonce(cle)}
                onClick={() => onChoix(cle)}
              >
                {libelle}
              </Button>
            ))}
          </div>
        ) : null}
        {pagination.hors_page.length > 0 ? (
          <div role="note" className="basis-full text-body-sm text-body">
            Hors page, faute de place :{" "}
            {pagination.hors_page.map((h) => `« ${h.titre} »`).join(", ")}.
          </div>
        ) : null}
      </div>
      <div
        tabIndex={0}
        aria-label={`Compte rendu : ${support.titre}`}
        role="region"
        className="min-h-0 flex-1 overflow-y-auto bg-canvas-soft-2 p-4 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset"
      >
        <div ref={ref}>
          <ol className="flex flex-col items-center gap-4">
            {pagination.pages.map((_, i) => (
              <li
                key={i}
                aria-label={`Page ${i + 1}`}
                className="overflow-hidden rounded-xs shadow-level-3"
                style={{ width: PAGE.largeur * facteur, height: PAGE.hauteur * facteur }}
              >
                <div className="origin-top-left" style={{ transform: `scale(${facteur})` }}>
                  <PageCompteRendu
                    support={support}
                    logo={logoAffichable(logo)}
                    pagination={pagination}
                    index={i}
                    variables={variables}
                  />
                </div>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </div>
  );
}
