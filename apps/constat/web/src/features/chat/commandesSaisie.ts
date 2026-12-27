// Spec 43 : commandes locales de la saisie (`/nouveau`, `/analyses`, `/usage`, `/copier`),
// traitées par l'interface et jamais envoyées à l'agent.
import type { SkillCommande } from "./commandes";

export type NomCommandeSaisie = "nouveau" | "analyses" | "usage" | "copier";

export interface CommandeSaisie {
  nom: NomCommandeSaisie;
  description: string;
}

export interface ActionsSaisie {
  nouvelleConversation: () => void;
  ouvrirAnalyses: () => void;
  ouvrirUsage: () => void;
  copierDerniereReponse: () => void;
  envoyerAgent: (texte: string) => void;
}

export type ResultatEnvoi = { local: true; commande: NomCommandeSaisie } | { local: false };

export interface GroupeSlash {
  titre: "Commandes" | "Skills";
  elements: readonly { nom: string; description: string }[];
}

export const COMMANDES_SAISIE: readonly CommandeSaisie[] = [
  { nom: "nouveau", description: "Ouvrir une nouvelle conversation" },
  { nom: "analyses", description: "Ouvrir la liste des analyses du projet" },
  { nom: "usage", description: "Ouvrir le détail du tour" },
  { nom: "copier", description: "Copier la dernière réponse" },
];

const NOMS_RESERVES = new Set<string>(COMMANDES_SAISIE.map((c) => c.nom));

/** Nom de la commande locale si le texte l'invoque en tête (`/nouveau` + espaces), sinon `null`. */
export function commandeSaisie(texte: string): NomCommandeSaisie | null {
  const trouve = /^\/([a-z0-9-]+)\s*$/.exec(texte);
  if (!trouve) return null;
  const nom = trouve[1];
  return nom && NOMS_RESERVES.has(nom) ? (nom as NomCommandeSaisie) : null;
}

/**
 * Une commande réservée suivie d'un texte ne part pas : la phrase qui le dit, sinon `null`. Le texte
 * reste dans la saisie.
 */
export function refusCommandeAvecTexte(texte: string): string | null {
  const nom = /^\/([a-z0-9-]+)\s+\S/.exec(texte)?.[1];
  if (!nom || !NOMS_RESERVES.has(nom)) return null;
  return `« /${nom} » s'envoie sans texte. Efface la suite pour lancer la commande.`;
}

/**
 * Route l'envoi de la saisie : exécute localement les quatre commandes réservées sans rien envoyer
 * à l'agent, transmet le reste non vide à `envoyerAgent`.
 */
export function traiterEnvoiSaisie(texte: string, actions: ActionsSaisie): ResultatEnvoi {
  const commande = commandeSaisie(texte);
  if (commande !== null) {
    if (commande === "nouveau") actions.nouvelleConversation();
    else if (commande === "analyses") actions.ouvrirAnalyses();
    else if (commande === "usage") actions.ouvrirUsage();
    else actions.copierDerniereReponse();
    return { local: true, commande };
  }
  if (texte.trim() !== "") {
    actions.envoyerAgent(texte);
  }
  return { local: false };
}

/** Propositions de la complétion `/` : « Commandes » puis « Skills », filtrés par préfixe. */
export function propositionsSlash(
  skills: readonly SkillCommande[],
  requete: string,
): GroupeSlash[] {
  const commandes = COMMANDES_SAISIE.filter((c) => c.nom.startsWith(requete));
  const skillsFiltres = skills.filter((s) => s.nom.startsWith(requete));
  const groupes: GroupeSlash[] = [];
  if (commandes.length > 0) groupes.push({ titre: "Commandes", elements: commandes });
  if (skillsFiltres.length > 0) groupes.push({ titre: "Skills", elements: skillsFiltres });
  return groupes;
}
