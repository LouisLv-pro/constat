// Galerie de développement (spec 55) : le support de démonstration dans chaque thème, chaque
// composition sur des données fixes, et les deux exports. Montée par `main.tsx` sur `/galerie`
// en développement seulement.

import { useEffect, useMemo, useState } from "react";
import { FileDown, Moon, Printer } from "lucide-react";
import { cn } from "../classes";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import { Diapositive } from "../composants/Diapositive";
import { Diaporama, useContextes } from "../Diaporama";
import { exporterDiaporamaHtml, imprimerPdf } from "../export";
import { HAUTEUR_DIAPO, LARGEUR_DIAPO } from "../miseEnPage";
import { cleDiapositive } from "../navigation";
import { chargerPolices, policesDeMarque } from "../polices";
import {
  CHEMIN_SOUS_TITRE,
  CHEMIN_TITRE,
  cheminAction,
  cheminTextePreuve,
  cheminTitreIntercalaire,
  cheminTitreSection,
} from "../textes";
import { logoAffichable, variablesDeMarque } from "../theme";
import type { Support } from "../types";
import { THEMES, supportAvecTheme } from "./donnees";

type Vue = "visionneuse" | "planche";

export default function Galerie() {
  const [themeId, setThemeId] = useState(THEMES[0]?.id ?? "clair");
  const [vue, setVue] = useState<Vue>("visionneuse");
  const [enCours, setEnCours] = useState<"html" | "pdf" | null>(null);
  const theme = THEMES.find((t) => t.id === themeId) ?? THEMES[0];
  const support = useMemo(() => (theme ? supportAvecTheme(theme) : null), [theme]);
  // Banc d'essai de l'édition au clic : tous les textes du support sont modifiables en place ;
  // la saisie validée n'est que signalée (le support de la galerie ne change pas).
  const [clique, setClique] = useState<string | null>(null);
  const edition = useMemo(
    () =>
      support
        ? { editables: cheminsDesTextes(support), onTexte: (chemin: string) => setClique(chemin) }
        : null,
    [support],
  );
  if (!theme || !support) return null;

  const exporter = async (format: "html" | "pdf") => {
    setEnCours(format);
    try {
      if (format === "html") await exporterDiaporamaHtml(support, theme.logo);
      else await imprimerPdf(support, theme.logo);
    } finally {
      setEnCours(null);
    }
  };

  return (
    <main className="flex h-dvh flex-col gap-4 bg-background p-6 text-foreground">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-display-sm">Galerie de la visionneuse</h1>
        <div className="flex flex-wrap items-center gap-2">
          <Groupe libelle="Thème du support">
            {THEMES.map((t) => (
              <Bascule key={t.id} actif={t.id === themeId} onClick={() => setThemeId(t.id)}>
                {t.libelle}
              </Bascule>
            ))}
          </Groupe>
          <Groupe libelle="Vue">
            <Bascule actif={vue === "visionneuse"} onClick={() => setVue("visionneuse")}>
              Visionneuse
            </Bascule>
            <Bascule actif={vue === "planche"} onClick={() => setVue("planche")}>
              Planche
            </Bascule>
          </Groupe>
          <Infobulle libelle="Interface sombre : le support garde son thème">
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label="Basculer l'interface en sombre"
              onClick={() => document.documentElement.classList.toggle("dark")}
            >
              <Moon />
            </Button>
          </Infobulle>
          <Button
            variant="outline"
            size="sm"
            disabled={enCours !== null}
            onClick={() => void exporter("html")}
          >
            <FileDown />
            {enCours === "html" ? "Export…" : "Diaporama (HTML)"}
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={enCours !== null}
            onClick={() => void exporter("pdf")}
          >
            <Printer />
            {enCours === "pdf" ? "Préparation…" : "PDF"}
          </Button>
        </div>
      </header>
      {vue === "visionneuse" ? (
        <Diaporama
          key={theme.id}
          support={support}
          logo={theme.logo}
          className="min-h-0 flex-1"
          edition={edition}
          controles={
            <span className="text-body-sm text-muted-foreground" aria-live="polite">
              {clique ? `Texte modifié : ${clique}` : "Clique un texte (masqué en plein écran)"}
            </span>
          }
        />
      ) : (
        <Planche support={support} logo={theme.logo} />
      )}
    </main>
  );
}

function Groupe({ libelle, children }: { libelle: string; children: React.ReactNode }) {
  return (
    <div
      role="group"
      aria-label={libelle}
      className="flex items-center gap-0.5 rounded-sm bg-muted p-0.5"
    >
      {children}
    </div>
  );
}

function Bascule({
  actif,
  onClick,
  children,
}: {
  actif: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={actif}
      onClick={onClick}
      className={cn(
        "h-7 rounded-sm px-2.5 text-body-sm transition-appui outline-none focus-visible:ring-3 focus-visible:ring-ring/50 motion-reduce:transition-none",
        actif
          ? "bg-background text-foreground shadow-level-1"
          : "text-muted-foreground hover:text-foreground",
      )}
    >
      {children}
    </button>
  );
}

/** Chemins des textes que `lire_textes` rendrait pour ce support (galerie seulement). */
function cheminsDesTextes(support: Support): Set<string> {
  const chemins = new Set([CHEMIN_TITRE, CHEMIN_SOUS_TITRE]);
  for (const d of support.diapositives) {
    if (d.gabarit === "sommaire") d.sections.forEach((_, i) => chemins.add(cheminTitreSection(i)));
    if (d.gabarit === "intercalaire") {
      const chemin = cheminTitreIntercalaire(d.chemin);
      if (chemin) chemins.add(chemin);
    }
    if (d.gabarit === "preuve") {
      for (const champ of ["titre", "sous_titre", "commentaire"] as const) {
        chemins.add(cheminTextePreuve(d.chemin, champ));
      }
    }
    if (d.gabarit === "conclusion") d.actions.forEach((_, k) => chemins.add(cheminAction(k)));
  }
  return chemins;
}

const ECHELLE_PLANCHE = 0.5;

/** Toutes les diapositives d'un coup d'œil, à demi-taille (rendu statique). */
function Planche({ support, logo }: { support: Support; logo: string | null }) {
  const logoSur = logoAffichable(logo);
  const variables = useMemo(() => variablesDeMarque(support.marque), [support.marque]);
  const contextes = useContextes(support, logoSur);
  useEffect(() => {
    void chargerPolices(policesDeMarque(support.marque));
  }, [support.marque]);
  return (
    <ol className="flex min-h-0 flex-1 flex-wrap content-start gap-6 overflow-y-auto pb-6">
      {support.diapositives.map((diapositive, i) => (
        <li key={cleDiapositive(diapositive)} className="flex flex-col gap-2">
          <div
            className="overflow-hidden rounded-sm shadow-level-2"
            style={{
              width: LARGEUR_DIAPO * ECHELLE_PLANCHE,
              height: HAUTEUR_DIAPO * ECHELLE_PLANCHE,
            }}
          >
            <div className="origin-top-left" style={{ transform: `scale(${ECHELLE_PLANCHE})` }}>
              <Diapositive
                diapositive={diapositive}
                contexte={contextes[i] ?? (contextes[0] as (typeof contextes)[number])}
                variables={variables}
                statique
              />
            </div>
          </div>
          <span className="text-caption text-muted-foreground">
            {i + 1}. {diapositive.gabarit}
            {diapositive.gabarit === "preuve"
              ? ` : ${diapositive.graphiques.map((g) => g.composition).join(" + ")}`
              : ""}
          </span>
        </li>
      ))}
    </ol>
  );
}
