// Spec 109 : une analyse montrée dans la conversation, en graphique ou en tableau. Python décide de
// la forme et des données ; la carte les lit à part (`lire_affichage`), les dessine et laisse
// choisir une autre forme.

import { memo, useCallback, useEffect, useRef, useState } from "react";
import { ChartColumn, ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { afficheMenuComposition, libelleComposition } from "@/features/support/compositions";
import { BoutonCopierCsv, TableauAnalyse } from "@/features/support/TableauAnalyse";
import type { Composition } from "@/features/visionneuse/types";
import { choisirFormeAffichage, lireAffichage, type AffichageLu } from "@/lib/projets";
import { APPARAIT_TARD, classes, focusRing, messageErreur } from "@/lib/ui";
import { hauteurLogique, hauteurReservee, largeurLogique, lignesDessinees } from "./affichages";
import { DessinHorsSupport, GardeDessin, useTaille } from "./DessinHorsSupport";

function useAffichage(projet: string, affichage: string) {
  const [lu, setLu] = useState<AffichageLu | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  /** Forme choisie dont la réponse n'est pas encore là. */
  const [choisie, setChoisie] = useState<Composition | null>(null);
  // Rang de la dernière demande : une réponse arrivée après une autre demande, ou après le
  // démontage, est ignorée.
  const rang = useRef(0);

  const demander = useCallback((reponse: Promise<AffichageLu>) => {
    const demande = ++rang.current;
    reponse.then(
      (recu) => {
        if (demande !== rang.current) return;
        setLu(recu);
        setChoisie(null);
      },
      (e: unknown) => {
        if (demande !== rang.current) return;
        setErreur(messageErreur(e));
        setChoisie(null);
      },
    );
  }, []);

  useEffect(() => {
    demander(lireAffichage(projet, affichage));
    return () => {
      rang.current += 1;
    };
  }, [demander, projet, affichage]);

  return {
    lu,
    erreur,
    forme: choisie ?? lu?.graphique.composition ?? null,
    relire() {
      setErreur(null);
      demander(lireAffichage(projet, affichage));
    },
    choisir(forme: Composition) {
      setChoisie(forme);
      setErreur(null);
      demander(choisirFormeAffichage(projet, affichage, forme));
    },
  };
}

function Dessin({ lu, largeur, titre }: { lu: AffichageLu; largeur: number; titre: string }) {
  const { graphique } = lu;
  if (graphique.composition === "tableau") {
    const { colonnes, lignes } = graphique.donnees;
    return (
      <TableauAnalyse
        colonnes={colonnes}
        lignes={lignes}
        legende={titre}
        avecCopie={false}
        replie={false}
      />
    );
  }
  if (largeur === 0) return null;
  return (
    // Une colonne trop étroite pour la forme fait défiler le cadre de côté.
    <div className="overflow-x-auto overscroll-x-contain">
      <DessinHorsSupport
        graphique={graphique}
        polarite={lu.polarite}
        largeur={largeurLogique(graphique, largeur)}
        hauteur={hauteurLogique(graphique.composition, lignesDessinees(graphique))}
      />
    </div>
  );
}

function MenuForme({
  formes,
  courante,
  onChoisir,
}: {
  formes: readonly Composition[];
  courante: Composition;
  onChoisir: (forme: Composition) => void;
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          aria-label={`Forme : ${libelleComposition(courante)}`}
        >
          <ChartColumn aria-hidden />
          Forme
          <ChevronDown aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      {/* En sombre, le menu a le fond de la carte qu'il couvre : un filet le détache. */}
      <DropdownMenuContent align="end" className="w-auto min-w-56 dark:border dark:border-hairline">
        <DropdownMenuRadioGroup
          value={courante}
          onValueChange={(forme) => {
            if (forme !== courante) onChoisir(forme as Composition);
          }}
        >
          {formes.map((forme) => (
            <DropdownMenuRadioItem key={forme} value={forme}>
              {libelleComposition(forme)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

interface Props {
  projet: string;
  /** Identifiant de la copie figée. */
  affichage: string;
  analyse: string;
  /** Forme et nombre de lignes connus de l'état du fil : ils réservent la place avant la lecture. */
  forme: Composition;
  lignes: number;
}

/**
 * Mémoïsée, avec des propriétés simples seulement : l'état du fil change à chaque morceau de la
 * réponse, la carte ne se redessine pas.
 */
export const Affichage = memo(function Affichage({
  projet,
  affichage,
  analyse,
  forme,
  lignes,
}: Props) {
  const { lu, erreur, forme: courante, relire, choisir } = useAffichage(projet, affichage);
  const carte = useRef<HTMLElement>(null);
  const cadre = useRef<HTMLDivElement>(null);
  const { largeur } = useTaille(cadre);
  const titre = lu?.libelle ?? analyse;
  const graphique = lu?.graphique;
  // Sans données ni attente, la ligne d'erreur n'a pas besoin de la place d'un graphique.
  const hauteur = graphique
    ? hauteurReservee(graphique.composition, lignesDessinees(graphique))
    : erreur
      ? undefined
      : hauteurReservee(forme, lignes);

  return (
    <figure
      ref={carte}
      tabIndex={-1}
      aria-label={titre}
      aria-busy={(lu === null && erreur === null) || courante !== (graphique?.composition ?? null)}
      className={classes(
        "@container grid min-w-0 grid-cols-1 gap-2 rounded-md border border-hairline bg-canvas p-4",
        "animate-in duration-200 ease-out fade-in motion-reduce:animate-none",
        focusRing,
      )}
    >
      {/* Deux lignes de titre et les boutons ont leur place dès le départ : l'en-tête ne bouge pas. */}
      <div className="flex min-h-10 flex-col gap-1 @md:flex-row @md:items-center @md:gap-4">
        <figcaption className="flex min-h-10 min-w-0 items-center @md:flex-1">
          <span title={titre} className="line-clamp-2 text-body-sm-strong wrap-break-word text-ink">
            {lu || erreur ? titre : null}
          </span>
        </figcaption>
        <div className="-mx-2.5 flex min-h-7 shrink-0 items-center gap-1 @md:mr-0">
          {graphique && courante && afficheMenuComposition(graphique) ? (
            <MenuForme formes={graphique.candidates} courante={courante} onChoisir={choisir} />
          ) : null}
          {lu ? <BoutonCopierCsv lignes={lu.lignes} colonnes={lu.colonnes} /> : null}
        </div>
      </div>
      <div ref={cadre} data-cadre className="relative min-w-0" style={{ minHeight: hauteur }}>
        {lu ? (
          // Une autre forme relève la garde.
          <GardeDessin donnees={lu}>
            <Dessin lu={lu} largeur={largeur} titre={titre} />
          </GardeDessin>
        ) : erreur ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-2 text-body-sm text-error-deep"
          >
            {erreur}
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="text-ink"
              onClick={() => {
                // Le bouton s'en va sous le focus.
                carte.current?.focus();
                relire();
              }}
            >
              Réessayer
            </Button>
          </div>
        ) : (
          <div aria-hidden className={classes("absolute inset-0", APPARAIT_TARD)}>
            <div className="size-full rounded-sm bg-canvas-soft-2 motion-safe:animate-pulse" />
          </div>
        )}
      </div>
      {lu && erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </figure>
  );
});
