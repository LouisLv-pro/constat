// Spec 112 : le catalogue et le calendrier se chargent à la demande (`React.lazy`). L'app mise à jour
// pendant qu'elle est ouverte, leurs fichiers n'existent plus : sans garde, toute la page tomberait.

import { Component, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useRetourFocus } from "@/components/useRetourFocus";

/** À poser autour d'un `Suspense` : `echec` prend la place de ce qui n'a pas pu se charger. */
export class GardeChargement extends Component<
  { echec: ReactNode; children: ReactNode },
  { echoue: boolean }
> {
  override state = { echoue: false };

  static getDerivedStateFromError() {
    return { echoue: true };
  }

  override render() {
    return this.state.echoue ? this.props.echec : this.props.children;
  }
}

/** Recharger est la seule issue : `React.lazy` retient l'échec. Le brouillon du message est gardé. */
export function EchecChargement({ quoi }: { quoi: string }) {
  return (
    <div className="grid max-w-sm justify-items-start gap-3">
      <p role="alert" className="text-body-sm text-ink">
        {quoi} n'a pas pu s'afficher. L'app a peut-être été mise à jour depuis que cette page est
        ouverte.
      </p>
      <Button type="button" variant="outline" size="sm" onClick={() => window.location.reload()}>
        Recharger la page
      </Button>
    </div>
  );
}

/** À la place du catalogue des trames. */
export function CatalogueIndisponible({ open, onFermer }: { open: boolean; onFermer: () => void }) {
  const retourFocus = useRetourFocus();
  return (
    <Dialog
      open={open}
      onOpenChange={(ouvert) => {
        if (!ouvert) onFermer();
      }}
    >
      <DialogContent aria-describedby={undefined} {...retourFocus}>
        <DialogHeader>
          <DialogTitle>Nouveau tableau de bord</DialogTitle>
        </DialogHeader>
        <EchecChargement quoi="Le catalogue des trames" />
      </DialogContent>
    </Dialog>
  );
}
