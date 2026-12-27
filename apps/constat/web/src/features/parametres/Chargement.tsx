import { APPARAIT_TARD, classes } from "@/lib/ui";
import { TEXTE_CHARGEMENT } from "./formulaires";

/** « Chargement… » d'une rubrique : ne clignote pas quand la lecture est courte. */
export function Chargement() {
  return (
    <p role="status" className={classes("text-body-sm text-mute", APPARAIT_TARD)}>
      {TEXTE_CHARGEMENT}
    </p>
  );
}
