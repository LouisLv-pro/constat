import { useEffect, useState } from "react";
import { listerModeles, listerProjets, type NomAssistant } from "@/lib/projets";
import { raisonAssistant } from "./modeleDefaut";

const abonnes = new Set<() => void>();

/**
 * Le modèle par défaut ou les fournisseurs ont pu changer (choix dans la carte, fermeture des
 * Paramètres) : les assistants affichés relisent leur état.
 */
export function signalerModeleChange() {
  for (const relire of abonnes) relire();
}

/**
 * Spec 94 : pourquoi l'assistant ne peut pas partir dans ce projet, ou `null`. Tant que l'état n'est
 * pas lu, ou s'il ne se lit pas, rien n'est bloqué : l'erreur de clé de l'agent reste le dernier filet.
 */
export function useRaisonAssistant(assistant: NomAssistant, projet: string): string | null {
  const [raison, setRaison] = useState<string | null>(null);
  useEffect(() => {
    let derniere = 0;
    const relire = () => {
      const demande = ++derniere;
      Promise.all([listerModeles(), listerProjets({ inclureArchives: true })])
        .then(([catalogue, projets]) => {
          if (demande !== derniere) return;
          const fiche = projets.find((p) => p.id === projet);
          setRaison(raisonAssistant(assistant, catalogue, fiche ?? {}));
        })
        .catch(() => undefined);
    };
    abonnes.add(relire);
    relire();
    return () => {
      derniere = -1;
      abonnes.delete(relire);
    };
  }, [assistant, projet]);
  return raison;
}
