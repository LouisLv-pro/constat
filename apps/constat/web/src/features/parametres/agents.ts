// Logique pure de la rubrique « Agents » (spec 20, partie 2). L'agent Python refuse aussi ; ces
// contrôles évitent seulement un aller-retour.
import type { OutilAgent } from "@/lib/projets";
import type { RefusFormulaire } from "./formulaires";

export const OUTILS_AGENT: { id: OutilAgent; libelle: string; aide: string }[] = [
  {
    id: "interroger",
    libelle: "Interroger",
    // Spec 109 : `afficher` suit `interroger`, sans case à lui.
    aide: "lit les données par des requêtes et les montre en graphique ou en tableau",
  },
  { id: "composer_support", libelle: "Composer un support", aide: "produit un support" },
  { id: "memoriser", libelle: "Mémoriser", aide: "retient une préférence ou une règle d'analyse" },
  {
    id: "enregistrer",
    libelle: "Enregistrer",
    aide: "ajoute un événement, un terme, une métrique ou le sens d'une source",
  },
];

export const MAX_DESCRIPTION_AGENT = 200;
const FORMAT_NOM = /^[a-z0-9-]{2,32}$/;

export interface BrouillonAgent {
  nom: string;
  description: string;
  skill: string;
  outils: OutilAgent[];
  /** Vide : le modèle par défaut. */
  modele: string;
  /** Spec 61 : niveau de réflexion que l'agent fixe. Vide ou absent : il ne fixe rien. */
  raisonnement?: string;
}

export function brouillonVide(): BrouillonAgent {
  return { nom: "", description: "", skill: "", outils: ["interroger"], modele: "" };
}

/** Champs qu'un refus peut viser, tels que les phrases du serveur les nomment. */
export const CHAMPS_AGENT = ["nom", "description", "skill", "outil", "modèle"];

/** Ce qui empêche d'enregistrer, avec le champ fautif, ou `null`. */
export function problemeAgent(b: BrouillonAgent): RefusFormulaire | null {
  if (!FORMAT_NOM.test(b.nom)) {
    return {
      champ: "nom",
      message: "Le nom : minuscules, chiffres et tirets, 2 à 32 caractères.",
    };
  }
  if (b.description.trim().length === 0) {
    return { champ: "description", message: "Décris l'agent en une phrase." };
  }
  if (b.description.length > MAX_DESCRIPTION_AGENT) {
    return {
      champ: "description",
      message: `La description tient en ${MAX_DESCRIPTION_AGENT} caractères au plus.`,
    };
  }
  if (!b.skill) {
    return { champ: "skill", message: "Choisis un skill : un agent n'a pas de prompt libre." };
  }
  if (b.outils.length === 0) return { champ: "outil", message: "Coche au moins un outil." };
  return null;
}

/** Coche ou décoche un outil en gardant l'ordre de `OUTILS_AGENT`. */
export function basculerOutil(
  outils: OutilAgent[],
  outil: OutilAgent,
  coche: boolean,
): OutilAgent[] {
  const choisis = new Set(outils);
  if (coche) choisis.add(outil);
  else choisis.delete(outil);
  return OUTILS_AGENT.map((o) => o.id).filter((id) => choisis.has(id));
}
