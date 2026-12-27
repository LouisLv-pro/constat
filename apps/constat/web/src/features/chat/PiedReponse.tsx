import { memo } from "react";
import { TriangleAlert } from "lucide-react";
import { donnerAvis } from "@/lib/projets";
import { BoutonsAvis } from "./BoutonsAvis";
import { CopierReponse } from "./CopierReponse";
import { chiffresDuMessage, ligneChiffres, memesDonnees, type ChiffresDuTour } from "./chiffres";

interface Props {
  projet: string;
  obtenirFil: () => string | null;
  idMessage: string | undefined;
  /** Texte brut de la réponse, pour « Copier ». */
  texte: string;
  chiffresDuTour: ChiffresDuTour | null | undefined;
  estAncien: boolean;
}

/**
 * Pied d'une réponse finale de l'assistant : ligne discrète du contrôle des chiffres (spec 40)
 * et boutons d'avis pouce haut / pouce bas (spec 32).
 */
function PiedReponseBrut({
  projet,
  obtenirFil,
  idMessage,
  texte,
  chiffresDuTour,
  estAncien,
}: Props) {
  const ligne = ligneChiffres(chiffresDuTour, idMessage, estAncien);
  const aAbsents =
    chiffresDuMessage(chiffresDuTour, idMessage)?.some((n) => n.etat === "absent") ?? false;

  if (!ligne && !idMessage) return null;

  return (
    <div className="grid gap-1.5">
      {ligne ? (
        <p
          className={
            aAbsents
              ? "inline-flex items-center gap-1.5 text-caption text-warning-deep"
              : "text-caption text-mute"
          }
        >
          {aAbsents ? <TriangleAlert aria-hidden className="size-3.5 shrink-0" /> : null}
          <span>{ligne}</span>
        </p>
      ) : null}
      {idMessage ? (
        <BoutonsAvis
          avant={<CopierReponse texte={texte} />}
          sujet="cette réponse"
          onEnvoyer={({ avis, motif }) =>
            donnerAvis({
              projet,
              avis,
              cible: "reponse",
              fil: obtenirFil(),
              message: idMessage,
              motif,
            })
          }
        />
      ) : null}
    </div>
  );
}

// Mémoïsé : pendant le flux, seul le pied de la réponse en cours doit se redessiner.
export const PiedReponse = memo(
  PiedReponseBrut,
  (avant, apres) =>
    avant.projet === apres.projet &&
    avant.obtenirFil === apres.obtenirFil &&
    avant.idMessage === apres.idMessage &&
    avant.texte === apres.texte &&
    avant.estAncien === apres.estAncien &&
    memesDonnees(avant.chiffresDuTour, apres.chiffresDuTour),
);
