import { describe, expect, it, vi } from "vitest";
import type { SkillCommande } from "./commandes";
import { refusCommandeAvecTexte } from "./commandesSaisie";

// Spec 43, « Commandes de la saisie, sans modèle » : quatre noms réservés (`/nouveau`,
// `/analyses`, `/usage`, `/copier`) traités par l'interface sans jamais rien envoyer à l'agent,
// proposés dans la complétion de `/` sous l'intertitre « Commandes ».
//
// Forme fixée par ces tests (module pur `features/chat/commandesSaisie.ts`) :
// - `COMMANDES_SAISIE` : les quatre commandes `{ nom, description }` (`nouveau`, `analyses`,
//   `usage`, `copier`) ;
// - `commandeSaisie(texte)` : rend le nom réservé si `texte` l'invoque en tête (`/nouveau`,
//   éventuellement suivi d'espaces), sinon `null` ;
// - `traiterEnvoiSaisie(texte, actions)` : exécute l'action locale correspondante sans appeler
//   `envoyerAgent` pour l'une des quatre commandes, sinon appelle `envoyerAgent(texte)` (sauf
//   texte vide ou d'espaces) ; rend `{ local: true, commande }` ou `{ local: false }` ;
// - `propositionsSlash(skills, requete)` : rend les groupes non vides de la complétion de `/`
//   (`"Commandes"` puis `"Skills"`), filtrés par préfixe sur `nom`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type NomCommandeSaisie = "nouveau" | "analyses" | "usage" | "copier";

interface CommandeSaisie {
  nom: NomCommandeSaisie;
  description: string;
}

interface ActionsSaisie {
  nouvelleConversation: () => void;
  ouvrirAnalyses: () => void;
  ouvrirUsage: () => void;
  copierDerniereReponse: () => void;
  envoyerAgent: (texte: string) => void;
}

type ResultatEnvoi = { local: true; commande: NomCommandeSaisie } | { local: false };

interface GroupeSlash {
  titre: "Commandes" | "Skills";
  elements: readonly { nom: string; description: string }[];
}

interface ModuleCommandesSaisie {
  COMMANDES_SAISIE: readonly CommandeSaisie[];
  commandeSaisie: (texte: string) => NomCommandeSaisie | null;
  traiterEnvoiSaisie: (texte: string, actions: ActionsSaisie) => ResultatEnvoi;
  propositionsSlash: (skills: readonly SkillCommande[], requete: string) => GroupeSlash[];
}

const CHEMIN = "./commandesSaisie";

async function charger(): Promise<ModuleCommandesSaisie> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleCommandesSaisie;
}

const SKILLS: SkillCommande[] = [
  { nom: "bilan", description: "Bilan périodique d'une mesure" },
  { nom: "comparer", description: "Comparaison de segments" },
  { nom: "nouveau-bilan", description: "Skill au nom proche de nouveau" },
];

function actionsSimulees() {
  return {
    nouvelleConversation: vi.fn<() => void>(),
    ouvrirAnalyses: vi.fn<() => void>(),
    ouvrirUsage: vi.fn<() => void>(),
    copierDerniereReponse: vi.fn<() => void>(),
    envoyerAgent: vi.fn<(texte: string) => void>(),
  };
}

describe("COMMANDES_SAISIE et commandeSaisie", () => {
  // Bug attrapé : une des quatre commandes réservées manque, ou sa description est vide.
  it("déclare exactement les quatre noms réservés avec une description", async () => {
    const { COMMANDES_SAISIE } = await charger();

    expect(COMMANDES_SAISIE.map((c) => c.nom)).toEqual(["nouveau", "analyses", "usage", "copier"]);
    for (const c of COMMANDES_SAISIE) {
      expect(c.description.trim()).not.toBe("");
    }
  });

  // Bug attrapé : `/nouveau` suivi d'une espace (inséré par la complétion) n'est plus reconnu,
  // ou l'une des quatre commandes est oubliée.
  it.each<[string, NomCommandeSaisie]>([
    ["/nouveau", "nouveau"],
    ["/nouveau ", "nouveau"],
    ["/analyses", "analyses"],
    ["/usage", "usage"],
    ["/copier", "copier"],
  ])("reconnaît %j comme la commande locale %s", async (texte, attendu) => {
    const { commandeSaisie } = await charger();

    expect(commandeSaisie(texte)).toBe(attendu);
  });

  // Bug attrapé : un skill légitime (`/bilan`, `/nouveau-bilan`) ou un message ordinaire qui cite
  // `/nouveau` est intercepté à tort au lieu de partir à l'agent.
  it.each([
    "/bilan",
    "/bilan mars 2026",
    "/nouveau-bilan",
    "voir /nouveau plus tard",
    " /nouveau",
    "/",
    "",
  ])("laisse passer %j (rend null)", async (texte) => {
    const { commandeSaisie } = await charger();

    expect(commandeSaisie(texte)).toBeNull();
  });
});

describe("refusCommandeAvecTexte", () => {
  // Bug attrapé : `/nouveau un truc` part à l'agent, qui répond « Skill inconnu : /nouveau ».
  it.each(["/nouveau un truc", "/copier\nma réponse"])("refuse %j par une phrase", (texte) => {
    expect(refusCommandeAvecTexte(texte)).toContain("s'envoie sans texte");
  });

  // Bug attrapé : un skill suivi de sa demande, ou une commande seule, est refusé lui aussi.
  it.each(["/nouveau", "/bilan mars 2026", "/nouveau-bilan mars", "voir /nouveau plus tard"])(
    "laisse passer %j",
    (texte) => {
      expect(refusCommandeAvecTexte(texte)).toBeNull();
    },
  );
});

describe("traiterEnvoiSaisie : exécution locale sans appel à l'agent", () => {
  // Bug attrapé : `/nouveau` part à l'agent comme un message ou comme un appel de skill inconnu
  // au lieu d'ouvrir une conversation neuve (critère de la spec 43).
  it("`/nouveau` ouvre une conversation neuve sans rien envoyer à l'agent", async () => {
    const { traiterEnvoiSaisie } = await charger();
    const actions = actionsSimulees();

    const sortie = traiterEnvoiSaisie("/nouveau", actions);

    expect(sortie).toEqual({ local: true, commande: "nouveau" });
    expect(actions.nouvelleConversation).toHaveBeenCalledTimes(1);
    expect(actions.envoyerAgent).not.toHaveBeenCalled();
    expect(actions.ouvrirAnalyses).not.toHaveBeenCalled();
    expect(actions.ouvrirUsage).not.toHaveBeenCalled();
    expect(actions.copierDerniereReponse).not.toHaveBeenCalled();
  });

  // Bug attrapé : `/analyses`, `/usage` ou `/copier` appelle la mauvaise action ou part à l'agent.
  it.each<[string, NomCommandeSaisie, keyof ActionsSaisie]>([
    ["/analyses", "analyses", "ouvrirAnalyses"],
    ["/usage", "usage", "ouvrirUsage"],
    ["/copier", "copier", "copierDerniereReponse"],
  ])("%s lance son action locale sans rien envoyer à l'agent", async (texte, nom, methode) => {
    const { traiterEnvoiSaisie } = await charger();
    const actions = actionsSimulees();

    const sortie = traiterEnvoiSaisie(texte, actions);

    expect(sortie).toEqual({ local: true, commande: nom });
    expect(actions[methode]).toHaveBeenCalledTimes(1);
    expect(actions.envoyerAgent).not.toHaveBeenCalled();
  });

  // Bug attrapé : un skill normal ou une question ordinaire est bloqué par le routeur local.
  it("transmet un skill ou un message ordinaire à l'agent sans déclencher d'action locale", async () => {
    const { traiterEnvoiSaisie } = await charger();
    const actions = actionsSimulees();

    expect(traiterEnvoiSaisie("/bilan mars 2026", actions)).toEqual({ local: false });
    expect(traiterEnvoiSaisie("CA par ville ?", actions)).toEqual({ local: false });

    expect(actions.envoyerAgent.mock.calls).toEqual([["/bilan mars 2026"], ["CA par ville ?"]]);
    expect(actions.nouvelleConversation).not.toHaveBeenCalled();
    expect(actions.ouvrirAnalyses).not.toHaveBeenCalled();
    expect(actions.ouvrirUsage).not.toHaveBeenCalled();
    expect(actions.copierDerniereReponse).not.toHaveBeenCalled();
  });

  // Bug attrapé : un message vide ou d'espaces appelle `envoyerAgent`.
  it("n'envoie rien sur un texte vide ou d'espaces", async () => {
    const { traiterEnvoiSaisie } = await charger();
    const actions = actionsSimulees();

    expect(traiterEnvoiSaisie("   ", actions)).toEqual({ local: false });
    expect(actions.envoyerAgent).not.toHaveBeenCalled();
  });
});

describe("propositionsSlash : complétion sous l'intertitre « Commandes »", () => {
  // Bug attrapé : les commandes locales n'apparaissent pas dans `/` ou se mélangent aux skills
  // sans l'intertitre « Commandes ».
  it("propose « Commandes » puis « Skills » quand l'utilisateur tape `/`", async () => {
    const { propositionsSlash } = await charger();

    const groupes = propositionsSlash(SKILLS, "");

    expect(groupes.map((g) => g.titre)).toEqual(["Commandes", "Skills"]);
    expect(groupes[0]?.elements.map((e) => e.nom)).toEqual([
      "nouveau",
      "analyses",
      "usage",
      "copier",
    ]);
    expect(groupes[1]?.elements.map((e) => e.nom)).toEqual(["bilan", "comparer", "nouveau-bilan"]);
  });

  // Bug attrapé : le filtre par préfixe laisse un groupe vide affiché, ou ne filtre qu'un des
  // deux groupes.
  it("filtre les deux groupes par préfixe et omet les groupes vides", async () => {
    const { propositionsSlash } = await charger();

    // « nou » trouve `/nouveau` en Commandes et `/nouveau-bilan` en Skills.
    const nou = propositionsSlash(SKILLS, "nou");
    expect(nou.map((g) => g.titre)).toEqual(["Commandes", "Skills"]);
    expect(nou[0]?.elements.map((e) => e.nom)).toEqual(["nouveau"]);
    expect(nou[1]?.elements.map((e) => e.nom)).toEqual(["nouveau-bilan"]);

    // « bil » ne laisse que Skills.
    const bil = propositionsSlash(SKILLS, "bil");
    expect(bil.map((g) => g.titre)).toEqual(["Skills"]);
    expect(bil[0]?.elements.map((e) => e.nom)).toEqual(["bilan"]);

    // « us » ne laisse que Commandes.
    const us = propositionsSlash(SKILLS, "us");
    expect(us.map((g) => g.titre)).toEqual(["Commandes"]);
    expect(us[0]?.elements.map((e) => e.nom)).toEqual(["usage"]);

    // Aucune correspondance : liste vide.
    expect(propositionsSlash(SKILLS, "zzz")).toEqual([]);
  });

  // Bug attrapé : sans aucun skill actif dans le projet, `/` affiche « Aucun skill » et masque
  // les quatre commandes locales.
  it("garde les commandes locales même quand le projet n'a aucun skill", async () => {
    const { propositionsSlash } = await charger();

    const groupes = propositionsSlash([], "");

    expect(groupes.map((g) => g.titre)).toEqual(["Commandes"]);
    expect(groupes[0]?.elements.map((e) => e.nom)).toEqual([
      "nouveau",
      "analyses",
      "usage",
      "copier",
    ]);
  });
});
