import { useEffect, useId, useState, type MouseEvent } from "react";
import { ArrowUp, Square } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import { classes } from "@/lib/ui";
import { boutonEnvoyer } from "./saisie";

interface Props {
  valeur: string;
  saisieBloquee: boolean;
  tourEnCours: boolean;
  onArreter: () => void;
  /** Spec 91 : des pièces sont jointes, « Envoyer » vaut sans texte. */
  aPieces?: boolean;
  /** Spec 94 : pourquoi l'envoi est bloqué, ou `null`. « Arrêter » reste actif. */
  raisonBloquee?: string | null;
}

/** Délai avant qu'« Arrêter » réponde, après la bascule depuis « Envoyer ». */
const DELAI_ARMEMENT_MS = 300;

/** Icône superposée à l'autre : fondu, échelle de 0,6 et 2 px de flou en 150 ms (spec 67). */
const ICONE =
  "col-start-1 row-start-1 transition-[opacity,scale,filter] duration-150 ease-out motion-reduce:transition-none";

/**
 * Spec 67 : un seul bouton pour envoyer et arrêter. Hors tour, ou pendant un tour avec un brouillon
 * (file de messages, spec 09) : « Envoyer », bouton `submit` du formulaire. Tour en cours et champ
 * vide : le même nœud devient « Arrêter » (`type="button"`) ; le focus ne bouge pas.
 */
export function BoutonEnvoi({
  valeur,
  saisieBloquee,
  tourEnCours,
  onArreter,
  aPieces,
  raisonBloquee = null,
}: Props) {
  const envoi = boutonEnvoyer({ valeur, saisieBloquee, tourEnCours, aPieces });
  const arret = tourEnCours && valeur.trim() === "" && !aPieces;
  const raison = arret ? null : raisonBloquee;
  const idRaison = useId();

  // Le clic qui envoie fait passer ce même bouton à « Arrêter » : un double-clic arrêterait le tour
  // qui vient de partir. « Arrêter » ne s'arme que 300 ms après la bascule (un bouton monté déjà en
  // arrêt l'est tout de suite) et ignore le second clic d'un double-clic.
  const [arme, setArme] = useState(arret);
  const [arretVu, setArretVu] = useState(arret);
  if (arretVu !== arret) {
    setArretVu(arret);
    setArme(false);
  }
  useEffect(() => {
    if (!arret || arme) return;
    const minuteur = window.setTimeout(() => setArme(true), DELAI_ARMEMENT_MS);
    return () => window.clearTimeout(minuteur);
  }, [arret, arme]);

  function arreter(event: MouseEvent<HTMLButtonElement>) {
    if (!arme || event.detail > 1) return;
    onArreter();
  }

  return (
    // Même arbre dans les deux états : le nœud du bouton ne change pas, le focus reste dessus.
    <>
      <Infobulle
        libelle={arret ? "Arrêter le tour" : (raison ?? envoi.nomAccessible)}
        raccourci={arret ? "Mod+." : undefined}
        annoncee={raison ? false : undefined}
      >
        <Button
          type={arret || raison ? "button" : "submit"}
          size="icon"
          variant={arret ? "outline" : "default"}
          className={classes(
            "rounded-full",
            raison !== null &&
              "cursor-not-allowed opacity-50 hover:bg-primary motion-safe:active:not-aria-[haspopup]:scale-100",
          )}
          aria-label={arret ? "Arrêter" : envoi.nomAccessible}
          // Bloqué avec une raison : `aria-disabled`, car un bouton `disabled` ne reçoit ni survol
          // ni focus et l'infobulle ne s'ouvrirait pas.
          aria-disabled={raison ? true : undefined}
          aria-describedby={raison ? idRaison : undefined}
          disabled={arret || raison ? false : !envoi.actif}
          onClick={arret ? arreter : undefined}
        >
          <span aria-hidden className="grid place-items-center">
            <ArrowUp
              className={classes(ICONE, arret ? "scale-60 opacity-0 blur-[2px]" : "opacity-100")}
            />
            <Square
              className={classes(
                ICONE,
                "size-3.5 fill-current",
                arret ? "opacity-100" : "scale-60 opacity-0 blur-[2px]",
              )}
            />
          </span>
        </Button>
      </Infobulle>
      {raison ? (
        <span id={idRaison} className="sr-only">
          {raison}
        </span>
      ) : null}
    </>
  );
}
