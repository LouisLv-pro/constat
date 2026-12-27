import type { RefObject } from "react";
import { PanelLeftOpen, Settings } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";

/**
 * Barre du projet repliée en bande d'icônes (spec 49, fenêtre de 1000 à 1359 px, ou barre repliée
 * à la main). Mêmes actions de base que la barre : la déplier, ouvrir les Paramètres.
 */
export function BandeIcones({
  onDeplier,
  onOuvrirParametres,
  roueRef,
}: {
  onDeplier: () => void;
  onOuvrirParametres: () => void;
  roueRef?: RefObject<HTMLButtonElement | null>;
}) {
  return (
    <nav
      aria-label="Barre du projet repliée"
      className="flex h-full w-14 shrink-0 flex-col items-center gap-2 border-r border-hairline bg-canvas-soft py-3"
    >
      <Infobulle libelle="Déplier la barre du projet" raccourci="Mod+\" cote="right">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Déplier la barre du projet"
          onClick={onDeplier}
        >
          <PanelLeftOpen aria-hidden />
        </Button>
      </Infobulle>
      <Infobulle libelle="Paramètres" raccourci="Mod+," cote="right">
        <Button
          ref={roueRef}
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Paramètres"
          onClick={onOuvrirParametres}
          className="mt-auto"
        >
          <Settings aria-hidden />
        </Button>
      </Infobulle>
    </nav>
  );
}
