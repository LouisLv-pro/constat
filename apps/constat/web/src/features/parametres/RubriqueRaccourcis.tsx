// Spec 43 : rubrique « Raccourcis » du groupe « Harnais » des Paramètres (lecture seule).
import { ListeRaccourcis } from "@/features/palette/ListeRaccourcis";

export function RubriqueRaccourcis() {
  return (
    <>
      <p className="text-body-sm text-mute">
        Liste en lecture seule des raccourcis clavier de l'application. Hors d'un champ de saisie,
        la touche ? ouvre cette même liste.
      </p>
      <ListeRaccourcis />
    </>
  );
}
