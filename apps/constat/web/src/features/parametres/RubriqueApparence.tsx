import { useState } from "react";
import { etatLocal, modifierEtatLocal } from "@/lib/etatInterface";
import { appliquerTheme, prefererSombreSysteme, type Theme } from "@/lib/theme";
import { ReglageEtapes } from "./Harnais";
import { ReglageNotifications } from "./ReglageNotifications";

const OPTIONS_THEME: { valeur: Theme; libelle: string; aide: string }[] = [
  { valeur: "clair", libelle: "Clair", aide: "Interface claire en permanence." },
  { valeur: "sombre", libelle: "Sombre", aide: "Interface sombre en permanence." },
  {
    valeur: "systeme",
    libelle: "Selon le système",
    aide: "Suit la préférence d'apparence du système (défaut).",
  },
];

/** Rubrique « Apparence » (spec 48) : préférences locales du poste (thème et affichage). */
export function RubriqueApparence() {
  const [theme, setTheme] = useState<Theme>(() => etatLocal().theme);

  const [proposer, setProposer] = useState(() => etatLocal().proposerQuestions);

  function choisirProposer(valeur: boolean) {
    setProposer(valeur);
    modifierEtatLocal((etat) => ({ ...etat, proposerQuestions: valeur }));
  }

  function choisirTheme(suivant: Theme) {
    setTheme(suivant);
    modifierEtatLocal((etat) => ({ ...etat, theme: suivant }));
    if (typeof document !== "undefined") {
      appliquerTheme(document.documentElement, suivant, prefererSombreSysteme());
    }
  }

  return (
    <>
      <p className="text-body-sm text-mute">
        Préférences enregistrées sur ce poste, sans effet sur les fichiers du projet ni sur les
        réglages du harnais.
      </p>

      <fieldset className="grid gap-1.5">
        <legend className="text-body-sm-strong text-ink">Thème</legend>
        {OPTIONS_THEME.map((option) => (
          <label key={option.valeur} className="flex items-start gap-2 text-body-sm text-ink">
            <input
              type="radio"
              name="theme-interface"
              checked={theme === option.valeur}
              onChange={() => choisirTheme(option.valeur)}
              className="mt-0.5 size-4 accent-primary"
            />
            <span>
              {option.libelle}
              <span className="block text-caption text-mute">{option.aide}</span>
            </span>
          </label>
        ))}
        <p className="pt-1 text-caption text-mute">
          Le support garde sa marque : son diaporama n'est pas assombri.
        </p>
      </fieldset>

      <ReglageEtapes />

      <label className="flex items-start gap-2 text-body-sm text-ink">
        <input
          type="checkbox"
          checked={proposer}
          onChange={(event) => choisirProposer(event.target.checked)}
          className="mt-0.5 size-4 accent-primary"
        />
        <span>
          Proposer des questions
          <span className="block text-caption text-mute">
            Questions de départ dans une conversation vide, et suites sous une réponse. Sans appel
            au modèle.
          </span>
        </span>
      </label>

      <ReglageNotifications />
    </>
  );
}
