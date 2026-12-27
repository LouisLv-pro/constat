import { useEffect, useRef } from "react";
import { Button } from "@/components/ui/button";
import { remplacementAConfirmer, type PieceJointe, type Puce } from "./pieces";
import { PucesPieces } from "./PucesPieces";
import { usePieces } from "./usePieces";

interface Props {
  projet: string;
  puces: readonly Puce[];
  /**
   * C'est au tour de ce message de déposer : il est en tête, et l'agent a reçu le précédent. Plus tôt,
   * deux fichiers de même nom s'écraseraient avant que l'agent lise le premier.
   */
  actif: boolean;
  sourcesLiees?: readonly string[];
  onDepose?: () => void;
  onPret: (pieces: PieceJointe[]) => void;
  /** Un bouton d'ici vient de servir et peut disparaître : le focus va à la saisie. */
  onGeste: () => void;
}

/**
 * Pièces d'un message envoyé pendant un tour (spec 107), sous son texte dans la file. Le serveur garde
 * leur dépôt jusqu'à la fin du tour. Un refus, une feuille ou un remplacement à confirmer se règlent
 * ici, la saisie reste libre.
 */
export function DepotEnFile({
  projet,
  puces,
  actif,
  sourcesLiees,
  onDepose,
  onPret,
  onGeste,
}: Props) {
  const pieces = usePieces({ projet, initiales: puces, onDepose, onPret });
  const parti = useRef(false);
  useEffect(() => {
    if (!actif || parti.current) return;
    parti.current = true;
    void pieces.preparer();
  }, [actif, pieces]);

  const enErreur = !pieces.occupe && pieces.puces.some((p) => p.erreur !== null);
  const aConfirmer = !pieces.occupe && pieces.puces.some(remplacementAConfirmer);

  return (
    <div className="grid justify-items-start gap-1.5 pb-0.5">
      <PucesPieces
        libelle="Pièces en dépôt"
        className=""
        puces={pieces.puces}
        sourcesLiees={sourcesLiees}
        onRetirer={(cle) => {
          pieces.retirer(cle);
          if (parti.current) void pieces.preparer();
          onGeste();
        }}
        onFeuille={(cle, feuille) => {
          pieces.choisirFeuille(cle, feuille);
          onGeste();
        }}
      />
      {enErreur || aConfirmer ? (
        <div className="flex flex-wrap gap-2">
          {enErreur ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => {
                void pieces.preparer();
                onGeste();
              }}
            >
              Réessayer
            </Button>
          ) : null}
          {aConfirmer ? (
            <Button
              type="button"
              size="sm"
              variant="outline"
              onClick={() => {
                void pieces.confirmerRemplacements();
                onGeste();
              }}
            >
              Remplacer la source
            </Button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
