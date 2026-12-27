// Spec 48 : logique pure des formulaires des Paramètres (chargement unique, ouverture de
// création avec focus, édition d'un agent existant dans le même formulaire).
import type { AgentUtilisateur, PorteeAgent } from "@/lib/projets";
import type { BrouillonAgent } from "./agents";

/** Texte de chargement unique dans toute la fenêtre Paramètres. */
export const TEXTE_CHARGEMENT = "Chargement…";

export interface Focalisable {
  focus: () => void;
}

export interface OuvertureCreation<B> {
  mode: "creation";
  brouillon: B;
  focusPlace: boolean;
}

export interface EtatFormulaireAgent {
  mode: "creation" | "edition";
  nomInitial: string | null;
  portee: PorteeAgent;
  brouillon: BrouillonAgent;
}

export interface DonneesEnregistrementAgent {
  portee: PorteeAgent;
  agent: Omit<AgentUtilisateur, "portee">;
}

/** Crée un brouillon neuf en mode création et pose le focus sur le premier champ s'il est monté. */
export function ouvrirCreation<B>(
  creerBrouillon: () => B,
  premierChamp?: Focalisable | null,
): OuvertureCreation<B> {
  const brouillon = creerBrouillon();
  if (premierChamp) {
    premierChamp.focus();
    return { mode: "creation", brouillon, focusPlace: true };
  }
  return { mode: "creation", brouillon, focusPlace: false };
}

/**
 * Liste à enregistrer après la saisie d'un formulaire : `element` prend la place `rang`, ou rejoint
 * la fin si le rang est négatif (élément neuf, ou disparu pendant la saisie).
 */
export function remplacerOuAjouter<T>(liste: readonly T[], rang: number, element: T): T[] {
  return rang < 0 ? [...liste, element] : liste.map((e, i) => (i === rang ? element : e));
}

/** Refus d'un formulaire : `champ`, s'il en vise un, est le seul champ marqué. */
export interface RefusFormulaire {
  champ: string | null;
  message: string;
}

/** Le serveur ne rend qu'une phrase : le champ fautif est le premier de `champs` qu'elle nomme. */
export function refusDuServeur(message: string, champs: readonly string[]): RefusFormulaire {
  const nomme = new RegExp(`\\b(${champs.join("|")})s?\\b`, "i").exec(message);
  return { champ: nomme?.[1]?.toLowerCase() ?? null, message };
}

/** Amène à l'écran un message qui vient d'apparaître (à passer en `ref`). */
export function montrer(element: HTMLElement | null) {
  element?.scrollIntoView({ block: "nearest" });
}

/** Ouvre un agent existant en mode édition dans le même `BrouillonAgent`, sans partager de tableau. */
export function brouillonEditionAgent(agent: AgentUtilisateur): EtatFormulaireAgent {
  return {
    mode: "edition",
    nomInitial: agent.nom,
    portee: agent.portee ?? "projet",
    brouillon: {
      nom: agent.nom,
      description: agent.description,
      skill: agent.skill,
      outils: [...agent.outils],
      modele: agent.modele ?? "",
      ...(agent.raisonnement ? { raisonnement: agent.raisonnement } : {}),
    },
  };
}

/** Vrai si au moins un champ ou la portée de l'agent ouvert diffère de l'état initial. */
export function estAgentModifie(
  initial: EtatFormulaireAgent,
  courant: EtatFormulaireAgent,
): boolean {
  if (initial.portee !== courant.portee) return true;
  const a = initial.brouillon;
  const b = courant.brouillon;
  if (
    a.nom !== b.nom ||
    a.description !== b.description ||
    a.skill !== b.skill ||
    a.modele !== b.modele ||
    (a.raisonnement ?? "") !== (b.raisonnement ?? "")
  ) {
    return true;
  }
  if (a.outils.length !== b.outils.length) return true;
  return a.outils.some((outil, i) => outil !== b.outils[i]);
}

/** Prépare `{ portee, agent }` pour `definirAgent` (description nettoyée, modèle vide -> `null`). */
export function donneesAgentAEnregistrer(etat: EtatFormulaireAgent): DonneesEnregistrementAgent {
  const modele = etat.brouillon.modele.trim();
  const raisonnement = (etat.brouillon.raisonnement ?? "").trim();
  return {
    portee: etat.portee,
    agent: {
      nom: etat.brouillon.nom.trim(),
      description: etat.brouillon.description.trim(),
      skill: etat.brouillon.skill,
      outils: [...etat.brouillon.outils],
      modele: modele === "" ? null : modele,
      ...(raisonnement === "" ? {} : { raisonnement }),
    },
  };
}
