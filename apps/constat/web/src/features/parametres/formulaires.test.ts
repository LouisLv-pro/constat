import { describe, expect, it, vi } from "vitest";
import type { AgentUtilisateur, OutilAgent, PorteeAgent } from "@/lib/projets";
import type { BrouillonAgent } from "./agents";

// Spec 48 : formulaires des Paramètres :
// - texte de chargement unique (« Chargement… ») ;
// - ouverture de « Nouveau… » (skill, agent, événement, terme, métrique) : brouillon neuf en mode
//   création et focus posé sur le premier champ ;
// - modification d'un agent existant dans le même formulaire que la création.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur
// `features/parametres/formulaires.ts` :
// - `TEXTE_CHARGEMENT` : `"Chargement…"` ;
// - `ouvrirCreation<B>(creerBrouillon, premierChamp?)` : crée le brouillon neuf, place le focus
//   sur `premierChamp` s'il existe (`premierChamp.focus()`), et rend `{ mode: "creation",
//   brouillon, focusPlace }` ;
// - `brouillonEditionAgent(agent)` : ouvre un `AgentUtilisateur` existant en mode `"edition"` dans
//   le même `BrouillonAgent` (`{ mode: "edition", nomInitial, portee, brouillon }`), sans partager
//   de référence mutable avec `agent` ;
// - `estAgentModifie(initial, courant)` : vrai si un champ ou la portée diffère ;
// - `donneesAgentAEnregistrer(etat)` : `{ portee, agent }` prêt pour `definirAgent` (description
//   nettoyée, `modele` vide ramené à `null`).
//
// Chargé par import dynamique sur chemin variable : tant que le module manque, chaque test échoue
// à l'exécution sans casser `tsc`.

interface Focalisable {
  focus: () => void;
}

interface OuvertureCreation<B> {
  mode: "creation";
  brouillon: B;
  focusPlace: boolean;
}

interface EtatFormulaireAgent {
  mode: "creation" | "edition";
  nomInitial: string | null;
  portee: PorteeAgent;
  brouillon: BrouillonAgent;
}

interface DonneesEnregistrementAgent {
  portee: PorteeAgent;
  agent: Omit<AgentUtilisateur, "portee">;
}

interface ModuleFormulaires {
  TEXTE_CHARGEMENT: string;
  ouvrirCreation: <B>(
    creerBrouillon: () => B,
    premierChamp?: Focalisable | null,
  ) => OuvertureCreation<B>;
  brouillonEditionAgent: (agent: AgentUtilisateur) => EtatFormulaireAgent;
  estAgentModifie: (initial: EtatFormulaireAgent, courant: EtatFormulaireAgent) => boolean;
  donneesAgentAEnregistrer: (etat: EtatFormulaireAgent) => DonneesEnregistrementAgent;
}

const CHEMIN = "./formulaires";

async function charger(): Promise<ModuleFormulaires> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleFormulaires;
}

const AGENT_EXISTANT: AgentUtilisateur = {
  nom: "analyste-sobre",
  description: "Analyse concise des ventes.",
  skill: "bilan",
  outils: ["interroger", "composer_support"],
  modele: "deepseek:deepseek-chat",
  portee: "global",
};

describe("TEXTE_CHARGEMENT", () => {
  // Bug attrapé : textes disparates (« Lecture des agents. », « Lecture des skills. ») au lieu du
  // texte unique « Chargement… » exigé par la spec.
  it("vaut exactement « Chargement… »", async () => {
    const { TEXTE_CHARGEMENT } = await charger();

    expect(TEXTE_CHARGEMENT).toBe("Chargement…");
  });
});

describe("ouvrir « Nouveau… » (skill, agent, événement, terme, métrique)", () => {
  // Bug attrapé : ouvrir « Nouveau skill » ne pose pas le focus sur le premier champ du formulaire.
  it("crée un brouillon neuf et met le focus sur le premier champ", async () => {
    const { ouvrirCreation } = await charger();
    const premierChamp = { focus: vi.fn() };
    const brouillonSkill = () => ({ nom: "", description: "", consignes: "" });

    const ouverture = ouvrirCreation(brouillonSkill, premierChamp);

    expect(ouverture.mode).toBe("creation");
    expect(ouverture.brouillon).toEqual({ nom: "", description: "", consignes: "" });
    expect(ouverture.focusPlace).toBe(true);
    expect(premierChamp.focus).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : l'ouverture lève si la référence du champ n'est pas encore montée.
  it("ne lève pas quand le premier champ est absent ou nul", async () => {
    const { ouvrirCreation } = await charger();

    const ouverture = ouvrirCreation(() => ({ nom: "" }), null);

    expect(ouverture.mode).toBe("creation");
    expect(ouverture.focusPlace).toBe(false);
  });
});

describe("modification d'un agent existant dans le même formulaire", () => {
  // Bug attrapé : un agent existant ne peut pas s'ouvrir en modification, ou perd son modèle, ses
  // outils ou sa portée à l'ouverture, ou mute l'objet de la liste.
  it("préremplit tous les champs de l'agent existant en mode édition sans le muter", async () => {
    const { brouillonEditionAgent } = await charger();
    const original = structuredClone(AGENT_EXISTANT);

    const etat = brouillonEditionAgent(original);

    expect(etat.mode).toBe("edition");
    expect(etat.nomInitial).toBe("analyste-sobre");
    expect(etat.portee).toBe("global");
    expect(etat.brouillon).toEqual({
      nom: "analyste-sobre",
      description: "Analyse concise des ventes.",
      skill: "bilan",
      outils: ["interroger", "composer_support"],
      modele: "deepseek:deepseek-chat",
    });
    // Modifier les outils du brouillon ne touche pas la liste affichée.
    etat.brouillon.outils.push("memoriser");
    expect(original.outils).toEqual(["interroger", "composer_support"]);
  });

  // Bug attrapé : un agent sans modèle (null/absent) ou sans portée explicite met `null` dans un
  // champ texte ou une mauvaise portée par défaut.
  it("normalise un modèle absent en chaîne vide et une portée absente en « projet »", async () => {
    const { brouillonEditionAgent } = await charger();
    const minimal: AgentUtilisateur = {
      nom: "lecteur",
      description: "Lit seulement.",
      skill: "bilan",
      outils: ["interroger"],
      modele: null,
    };

    const etat = brouillonEditionAgent(minimal);

    expect(etat.portee).toBe("projet");
    expect(etat.brouillon.modele).toBe("");
  });

  // Bug attrapé : une modification sur l'agent existant n'est pas détectée par la garde des
  // brouillons (ou un agent intact est cru modifié).
  it("détecte toute modification de l'agent ouvert et retombe à faux si l'on revient à l'état initial", async () => {
    const { brouillonEditionAgent, estAgentModifie } = await charger();
    const initial = brouillonEditionAgent(AGENT_EXISTANT);
    const copie = brouillonEditionAgent(AGENT_EXISTANT);

    expect(estAgentModifie(initial, copie)).toBe(false);
    expect(
      estAgentModifie(initial, {
        ...copie,
        brouillon: { ...copie.brouillon, description: "Autre phrase." },
      }),
    ).toBe(true);
    expect(
      estAgentModifie(initial, {
        ...copie,
        brouillon: { ...copie.brouillon, outils: ["interroger"] as OutilAgent[] },
      }),
    ).toBe(true);
    expect(estAgentModifie(initial, { ...copie, portee: "projet" })).toBe(true);
  });

  // Bug attrapé : enregistrer un agent modifié envoie `modele: ""` au lieu de `null` (refusé par
  // le serveur) ou garde des espaces autour de la description.
  it("prépare les données à enregistrer pour definirAgent", async () => {
    const { brouillonEditionAgent, donneesAgentAEnregistrer } = await charger();
    const etat = brouillonEditionAgent({
      ...AGENT_EXISTANT,
      description: "  Nouvelle description.  ",
      modele: null,
    });

    expect(donneesAgentAEnregistrer(etat)).toEqual({
      portee: "global",
      agent: {
        nom: "analyste-sobre",
        description: "Nouvelle description.",
        skill: "bilan",
        outils: ["interroger", "composer_support"],
        modele: null,
      },
    });
  });
});
