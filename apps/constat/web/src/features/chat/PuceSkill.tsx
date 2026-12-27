import { useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { listerSkills } from "@/lib/projets";
import { appliquerPuceSkill, creerActionPuceSkill } from "./suggestionSkill";
import type { DecisionDuTour } from "./types";

interface Props {
  projet: string;
  decision: DecisionDuTour | null | undefined;
  skillCourant?: string | null;
  saisie: string;
  disabled?: boolean;
  parametresOuverts?: boolean;
  onInserer: (texte: string) => void;
}

/**
 * Puce « Utiliser /nom ? » proposée en mode `actif` pour la décision `skill` de Jev (spec 42).
 * Un clic insère `/<nom> ` en tête de la saisie sans jamais envoyer le message.
 */
export function PuceSkill({
  projet,
  decision,
  skillCourant = null,
  saisie,
  disabled = false,
  parametresOuverts = false,
  onInserer,
}: Props) {
  const [skillsActifs, setSkillsActifs] = useState<{ projet: string; noms: string[] } | null>(null);
  const [annonce, setAnnonce] = useState("");

  const actifPourSkill =
    decision?.mode === "actif" &&
    typeof decision.reponse === "string" &&
    decision.reponse !== "" &&
    decision.reponse !== "aucun" &&
    decision.reponse !== skillCourant;

  useEffect(() => {
    if (!actifPourSkill || parametresOuverts) return;
    let annule = false;
    listerSkills(projet)
      .then((liste) => {
        if (!annule) {
          setSkillsActifs({ projet, noms: liste.filter((s) => s.actif).map((s) => s.nom) });
        }
      })
      .catch(() => {
        if (!annule) setSkillsActifs({ projet, noms: [] });
      });
    return () => {
      annule = true;
    };
  }, [actifPourSkill, parametresOuverts, projet]);

  const nomsActifs = skillsActifs?.projet === projet ? skillsActifs.noms : [];
  const action = creerActionPuceSkill(
    decision,
    nomsActifs,
    (nom) => {
      onInserer(appliquerPuceSkill(saisie, nom));
      setAnnonce(`Commande /${nom} insérée dans la saisie.`);
    },
    skillCourant,
  );

  // Une fois la commande dans la saisie, la puce a fait son travail : elle disparaît.
  const dejaInseree =
    action.puce !== null &&
    (saisie === `/${action.puce.nom}` || saisie.startsWith(`/${action.puce.nom} `));
  if (!action.puce || dejaInseree) {
    return (
      <span role="status" aria-live="polite" className="sr-only">
        {annonce}
      </span>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={disabled}
        onClick={() => action.cliquer()}
      >
        <Sparkles aria-hidden />
        {action.puce.libelle}
      </Button>
      <span role="status" aria-live="polite" className="sr-only">
        {annonce}
      </span>
    </div>
  );
}
