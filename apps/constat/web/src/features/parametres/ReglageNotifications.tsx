import { useState } from "react";
import { etatLocal, modifierEtatLocal } from "@/lib/etatInterface";
import { adaptateurNavigateur, choisirReglageNotifications } from "@/lib/notifications";

/**
 * Réglage des notifications de fin de tour (spec 49). La permission du navigateur n'est demandée
 * qu'ici, quand on choisit « Notifier », jamais au chargement.
 */
export function ReglageNotifications() {
  const [actif, setActif] = useState(() => etatLocal().notifications);
  const [probleme, setProbleme] = useState<string | null>(null);

  async function choisir(souhaite: boolean) {
    setProbleme(null);
    let valeur = souhaite;
    if (souhaite) {
      const adaptateur = adaptateurNavigateur();
      const permission = await choisirReglageNotifications(true, adaptateur);
      if (permission === null) {
        valeur = false;
        setProbleme("Ce navigateur ne permet pas les notifications.");
      } else if (permission !== "granted") {
        valeur = false;
        setProbleme(
          "Le navigateur n'a pas accordé la permission : autorise les notifications pour ce site, puis réessaie.",
        );
      }
    }
    setActif(valeur);
    modifierEtatLocal((etat) => ({ ...etat, notifications: valeur }));
  }

  const options = [
    { valeur: false, libelle: "Ne pas notifier", aide: "Aucune notification (défaut)." },
    {
      valeur: true,
      libelle: "Notifier",
      aide: "Quand un tour se termine et que la fenêtre n'a pas le focus. Sans chiffre ni extrait de réponse.",
    },
  ];

  return (
    <fieldset className="grid gap-1.5">
      <legend className="text-body-sm-strong text-ink">Notifications</legend>
      {options.map((option) => (
        <label key={option.libelle} className="flex items-start gap-2 text-body-sm text-ink">
          <input
            type="radio"
            name="notifications-interface"
            checked={actif === option.valeur}
            onChange={() => void choisir(option.valeur)}
            className="mt-0.5 size-4 accent-primary"
          />
          <span>
            {option.libelle}
            <span className="block text-caption text-mute">{option.aide}</span>
          </span>
        </label>
      ))}
      <p role="status" className="text-caption text-error-deep empty:hidden">
        {probleme}
      </p>
    </fieldset>
  );
}
