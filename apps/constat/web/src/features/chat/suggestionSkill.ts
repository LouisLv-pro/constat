// Spec 42 (interface) : logique pure de la puce « Utiliser /nom ? » proposée par la décision
// `skill` de Jev en mode `actif`. La puce ne fait que proposer : rien n'est inséré sans clic.

export type ModeDecision = "coupe" | "ombre" | "actif";

export interface DecisionSkill {
  mode: ModeDecision;
  reponse: string | boolean;
  probabilite: number;
}

export interface PuceSkill {
  nom: string;
  libelle: string;
}

export interface ActionPuceSkill {
  puce: PuceSkill | null;
  cliquer: () => void;
}

/**
 * Calcule la puce à proposer pour une décision `skill`, ou `null` hors mode `actif`, pour
 * `aucun`, pour un skill inactif/inconnu, ou si ce skill vient déjà d'être appelé dans le tour.
 */
export function puceSkill(
  decision: DecisionSkill | null | undefined,
  skillsActifs: readonly string[],
  skillCourant?: string | null,
): PuceSkill | null {
  if (!decision || decision.mode !== "actif") return null;
  if (typeof decision.reponse !== "string") return null;
  const nom = decision.reponse;
  if (!nom || nom === "aucun") return null;
  if (!skillsActifs.includes(nom)) return null;
  if (skillCourant === nom) return null;
  return { nom, libelle: `Utiliser /${nom} ?` };
}

/** Place `/<nom> ` en tête de la saisie, sans doubler la commande si elle y est déjà. */
export function appliquerPuceSkill(saisie: string, nom: string): string {
  const prefixe = `/${nom} `;
  if (saisie.startsWith(prefixe)) return saisie;
  if (saisie === `/${nom}`) return prefixe;
  return `${prefixe}${saisie}`;
}

/**
 * Prépare la puce et son action de clic. La création n'appelle jamais `inserer` ; `cliquer()`
 * n'appelle `inserer(puce.nom)` que lorsqu'une puce est active.
 */
export function creerActionPuceSkill(
  decision: DecisionSkill | null | undefined,
  skillsActifs: readonly string[],
  inserer: (nom: string) => void,
  skillCourant?: string | null,
): ActionPuceSkill {
  const puce = puceSkill(decision, skillsActifs, skillCourant);
  return {
    puce,
    cliquer: () => {
      if (puce) inserer(puce.nom);
    },
  };
}
