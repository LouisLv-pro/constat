// Spec 43 : boîte d'aide des raccourcis ouverte par la touche `?` hors d'un champ de saisie.
// Affiche exactement la même liste que la rubrique « Raccourcis » des Paramètres.
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { ListeRaccourcis } from "./ListeRaccourcis";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  retourFocus: HTMLElement | null;
}

export function AideRaccourcis({ open, onOpenChange, retourFocus }: Props) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        sansAnimation
        className="max-h-[85dvh] overflow-y-auto sm:max-w-lg"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (retourFocus?.isConnected) retourFocus.focus();
        }}
      >
        <DialogHeader>
          <DialogTitle>Raccourcis clavier</DialogTitle>
          <DialogDescription>
            Tous les raccourcis disponibles dans l'application, en lecture seule.
          </DialogDescription>
        </DialogHeader>
        <ListeRaccourcis />
      </DialogContent>
    </Dialog>
  );
}
