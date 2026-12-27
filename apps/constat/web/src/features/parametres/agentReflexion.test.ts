import { afterEach, describe, expect, it, vi } from "vitest";
import { definirAgent, definirClient } from "@/lib/projets";

// Spec 61, « Rubrique Agents » : le formulaire d'un agent gagne un champ « Réflexion » (le serveur
// l'accepte déjà, clé `raisonnement` de `definir_agent`). Vide : l'agent ne fixe rien.
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - `BrouillonAgent` (`features/parametres/agents.ts`) gagne `raisonnement` (texte), vide ou
//   absent par défaut (`brouillonVide()`) ;
// - `brouillonEditionAgent(agent)` (`formulaires.ts`) le reprend de l'agent (vide ou absent sans
//   niveau) ; `estAgentModifie` voit son changement ; `donneesAgentAEnregistrer` le rend dans
//   `agent`, vide ramené à `null` ou omis ;
// Vide ou absent est laissé libre : `formulaires.test.ts` compare brouillon et données par
// `toEqual` exact, et ne reste vert que si la clé est omise quand elle est vide.
// - `definirAgent` (`lib/projets.ts`) transmet `raisonnement` à l'action `definir_agent`.
// Les modules du formulaire sont chargés à l'exécution, avec des types locaux : tant que le champ
// manque, chaque test échoue, pas la compilation.

type Outil = "interroger" | "composer_support" | "memoriser";
type Portee = "projet" | "global";

interface Brouillon {
  nom: string;
  description: string;
  skill: string;
  outils: Outil[];
  modele: string;
  raisonnement?: string;
}

interface Agent {
  nom: string;
  description: string;
  skill: string;
  outils: Outil[];
  modele?: string | null;
  raisonnement?: string | null;
  portee?: Portee;
}

interface EtatFormulaire {
  mode: "creation" | "edition";
  nomInitial: string | null;
  portee: Portee;
  brouillon: Brouillon;
}

interface ModuleAgents {
  brouillonVide: () => Brouillon;
}

interface ModuleFormulaires {
  brouillonEditionAgent: (agent: Agent) => EtatFormulaire;
  estAgentModifie: (initial: EtatFormulaire, courant: EtatFormulaire) => boolean;
  donneesAgentAEnregistrer: (etat: EtatFormulaire) => { portee: Portee; agent: Agent };
}

const CHEMIN_AGENTS = "./agents";
const CHEMIN_FORMULAIRES = "./formulaires";

async function charger(): Promise<ModuleAgents & ModuleFormulaires> {
  const agents = (await import(/* @vite-ignore */ CHEMIN_AGENTS)) as ModuleAgents;
  const formulaires = (await import(/* @vite-ignore */ CHEMIN_FORMULAIRES)) as ModuleFormulaires;
  return { ...agents, ...formulaires };
}

const AGENT: Agent = {
  nom: "analyste-profond",
  description: "Analyse détaillée des marges.",
  skill: "bilan",
  outils: ["interroger"],
  modele: null,
  raisonnement: "high",
  portee: "projet",
};

function clientSimule() {
  const wait = vi.fn().mockResolvedValue({ ok: true, erreur: null, resultat: null });
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

describe("champ « Réflexion » du formulaire d'un agent", () => {
  // Bug attrapé : ouvrir un agent en modification perd son niveau, et l'enregistrer l'efface ;
  // ou un agent neuf, ou sans niveau, en reçoit un que l'utilisateur n'a pas choisi.
  it("reprend le niveau de l'agent ouvert, vide pour un agent neuf ou sans niveau", async () => {
    const { brouillonVide, brouillonEditionAgent } = await charger();

    expect(brouillonEditionAgent(AGENT).brouillon.raisonnement).toBe("high");
    const sansNiveau = brouillonEditionAgent({ ...AGENT, raisonnement: null });
    expect(sansNiveau.brouillon.raisonnement ?? "").toBe("");
    expect(brouillonVide().raisonnement ?? "").toBe("");
  });

  // Bug attrapé : changer seulement le niveau ne marque pas le formulaire modifié : le bouton
  // « Enregistrer » reste inactif et la garde des brouillons laisse partir sans prévenir.
  it("marque le formulaire modifié quand seul le niveau change", async () => {
    const { brouillonEditionAgent, estAgentModifie } = await charger();
    const initial = brouillonEditionAgent(AGENT);
    const courant = { ...initial, brouillon: { ...initial.brouillon, raisonnement: "low" } };

    expect(estAgentModifie(initial, courant)).toBe(true);
  });

  // Bug attrapé : le niveau choisi n'est pas mis dans les données à enregistrer, ou un champ
  // vide envoie `""` (refusé par le serveur : « un mot court en minuscules »).
  it("prépare le niveau à enregistrer, vide ramené à rien", async () => {
    const { brouillonEditionAgent, donneesAgentAEnregistrer } = await charger();
    const etat = brouillonEditionAgent(AGENT);
    const vide = { ...etat, brouillon: { ...etat.brouillon, raisonnement: "" } };

    expect(donneesAgentAEnregistrer(etat).agent.raisonnement).toBe("high");
    expect(donneesAgentAEnregistrer(vide).agent.raisonnement ?? null).toBeNull();
  });
});

describe("envoi à definir_agent", () => {
  // Bug attrapé : `definirAgent` ne recopie que les champs connus de la spec 20 : le niveau
  // choisi dans le formulaire n'arrive jamais au serveur ; ou, champ vidé, une valeur vide part
  // (refusée par le serveur) au lieu d'effacer le niveau.
  it("transmet raisonnement à l'action, et rien quand le champ est vide", async () => {
    const { brouillonEditionAgent, donneesAgentAEnregistrer } = await charger();
    const wait = clientSimule();
    const etat = brouillonEditionAgent(AGENT);
    const vide = { ...etat, brouillon: { ...etat.brouillon, raisonnement: "" } };

    for (const formulaire of [etat, vide]) {
      const { portee, agent } = donneesAgentAEnregistrer(formulaire);
      await definirAgent("ventes", portee, agent);
    }

    expect(wait).toHaveBeenCalledTimes(2);
    type Appel = [unknown, string, { input: Agent }];
    const [[, graphe, plein], [, , efface]] = wait.mock.calls as [Appel, Appel];
    expect(graphe).toBe("projet");
    expect(plein.input).toMatchObject({
      action: "definir_agent",
      projet: "ventes",
      nom: "analyste-profond",
      raisonnement: "high",
    });
    expect(efface.input.raisonnement ?? null).toBeNull();
  });
});
