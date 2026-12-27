// Galerie de développement d'un tableau de bord (spec 112), à côté de celle de la visionneuse : le
// vrai panneau, une fausse réponse de l'agent. Montée par `main.tsx` sur `/galerie-tableaux`, en
// développement seulement.

import { useState } from "react";
import { Moon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { definirClient } from "@/lib/projets";
import CatalogueTrames from "../CatalogueTrames";
import { TableauDeBord } from "../TableauDeBord";
import { messageTrame } from "../trames";
import { clientDeGalerie } from "./donnees";

const LARGEURS = [360, 720, 960, 1280] as const;

// Ce module n'est chargé que sur cette page : le faux client ne sert à rien d'autre.
definirClient(clientDeGalerie(500));

export default function GalerieTableaux() {
  const [largeur, setLargeur] = useState<number>(720);
  const [agrandi, setAgrandi] = useState(false);
  const [version, setVersion] = useState(2);
  const [demande, setDemande] = useState("");
  const [catalogue, setCatalogue] = useState(false);

  return (
    <main className="flex h-dvh flex-col bg-canvas text-ink">
      <header className="flex flex-wrap items-center gap-2 border-b border-hairline p-3">
        <h1 className="mr-auto text-body-sm-strong">Galerie des tableaux de bord</h1>
        {LARGEURS.map((l) => (
          <Button
            key={l}
            type="button"
            variant="outline"
            size="sm"
            aria-pressed={largeur === l}
            onClick={() => setLargeur(l)}
          >
            {l} px
          </Button>
        ))}
        <Button type="button" variant="outline" size="sm" onClick={() => setVersion((v) => v + 1)}>
          Nouvelle version
        </Button>
        <Button type="button" variant="outline" size="sm" onClick={() => setCatalogue(true)}>
          Catalogue
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Basculer en sombre"
          onClick={() => document.documentElement.classList.toggle("dark")}
        >
          <Moon aria-hidden />
        </Button>
        <p role="status" className="basis-full text-caption text-mute empty:hidden">
          {demande}
        </p>
      </header>
      <div className="min-h-0 flex-1" style={{ width: agrandi ? "100%" : largeur }}>
        <TableauDeBord
          projet="galerie"
          tableau="ventes"
          titre="Ventes"
          version={version}
          donnees="galerie"
          agrandi={agrandi}
          onAgrandir={setAgrandi}
          onFermer={() => setDemande("Fermé.")}
          onCorriger={setDemande}
          onChange={async () => setVersion((v) => v + 1)}
        />
      </div>
      <CatalogueTrames
        projet="galerie"
        open={catalogue}
        sansAnimation={false}
        onFermer={() => setCatalogue(false)}
        onChoisir={(nom) => setDemande(messageTrame(nom))}
      />
    </main>
  );
}
