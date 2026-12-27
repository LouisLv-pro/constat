import { describe, expect, it, vi } from "vitest";
import { IDS_RUBRIQUES } from "./rubriques";

// Spec 30 (interface) : « Certifier » ouvre la question à valider, préremplie avec le dernier
// message de l'utilisateur, sans rien envoyer avant la validation ; une requête `cassee` affiche sa
// raison ; « Retirer » demande confirmation. Logique pure : les composants ne font que lier ces
// fonctions à des éléments.
//
// Forme fixée par ces tests (la spec ne nomme pas les fonctions), module pur
// `features/parametres/certifiees.ts` :
// - `questionAPreremplir(messages)` : le texte du dernier message de type `human` (contenu en
//   chaîne, ou en blocs `{ type: "text", text }` mis bout à bout), coupé à 300 caractères (le
//   serveur refuse davantage) ; chaîne vide sans message de l'utilisateur ;
// - `creerCertification(envoyer)` : `{ ouvrir(analyse, messages), question(), modifier(texte),
//   valider(), annuler(), etat() }`. `ouvrir` préremplit la question et n'appelle pas `envoyer`,
//   `modifier` non plus. `valider` appelle `envoyer(analyse, question)` une seule fois, ferme au
//   succès ; une question vide (ou d'espaces) ou de plus de 300 caractères n'appelle rien et pose
//   `etat().erreur` ; un refus (promesse rejetée) laisse `ouverte` vrai, pose `erreur` au message
//   du refus et garde la question saisie. `enCours` est vrai tant que `envoyer` n'a pas répondu :
//   une seconde validation n'appelle pas `envoyer` une seconde fois. `annuler` ferme sans appel ;
// - `raisonDeLaRequete(requete)` : la `raison` d'une requête `cassee`, `null` sinon ;
// - `estCertifiee(requetes, idAnalyse)` : vrai pour toute requête listée, `cassee` comprise (une
//   requête cassée reste certifiée) ;
// - `confirmationRetrait(requete)` : `{ titre, perte }`, le titre nomme l'`id`, `perte` dit que
//   l'analyse reste (« analyse ») ;
// - `creerRetrait(retirer)` : `{ demander(requete), annuler(), confirmer(), enAttente() }` ; rien
//   n'est retiré avant `confirmer`, qui appelle `retirer(requete)` une seule fois et ferme ;
// - `resumeRelance(relancees)` : « 4 requêtes certifiées relancées, 1 cassée » (chaîne vide sans
//   requête ; accords au singulier et au pluriel ; la partie « cassée » absente quand aucune).
// - `IDS_RUBRIQUES` (rubriques.ts) gagne `requetes-certifiees`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Etat = "a_jour" | "cassee" | "a_relancer";

interface Requete {
  id: string;
  question: string;
  sql: string;
  tables: string[];
  etat?: Etat;
  raison?: string;
}

interface Message {
  type: string;
  content: unknown;
}

interface EtatCertification {
  ouverte: boolean;
  erreur: string | null;
  enCours: boolean;
}

interface Certification {
  ouvrir: (analyse: string, messages: Message[]) => void;
  question: () => string;
  modifier: (texte: string) => void;
  valider: () => Promise<void>;
  annuler: () => void;
  etat: () => EtatCertification;
}

interface Retrait {
  demander: (requete: Requete) => void;
  annuler: () => void;
  confirmer: () => Promise<void>;
  enAttente: () => Requete | null;
}

interface ModuleCertifiees {
  questionAPreremplir: (messages: Message[]) => string;
  creerCertification: (
    envoyer: (analyse: string, question: string) => Promise<unknown>,
  ) => Certification;
  raisonDeLaRequete: (requete: Requete) => string | null;
  estCertifiee: (requetes: Requete[], idAnalyse: string) => boolean;
  confirmationRetrait: (requete: Requete) => { titre: string; perte: string };
  creerRetrait: (retirer: (requete: Requete) => unknown) => Retrait;
  resumeRelance: (relancees: { id: string; etat: Etat }[]) => string;
}

const CHEMIN = "./certifiees";

async function charger(): Promise<ModuleCertifiees> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleCertifiees>;
  return module as ModuleCertifiees;
}

const FIL: Message[] = [
  { type: "human", content: "Quel est le CA net par mois ?" },
  { type: "ai", content: "Voici le CA net par mois." },
  { type: "human", content: "Et par ville ?" },
  { type: "ai", content: "Voici le CA net par ville." },
];

function requete(id: string, etat?: Etat, raison?: string): Requete {
  return { id, question: `Question de ${id}`, sql: "SELECT 1", tables: ["ventes"], etat, raison };
}

describe("questionAPreremplir", () => {
  it("rend le dernier message de l'utilisateur, pas celui du modèle ni le premier", async () => {
    const { questionAPreremplir } = await charger();

    expect(questionAPreremplir(FIL)).toBe("Et par ville ?");
  });

  it("assemble un message fait de blocs de texte", async () => {
    const { questionAPreremplir } = await charger();
    const blocs: Message = {
      type: "human",
      content: [
        { type: "text", text: "CA net " },
        { type: "text", text: "par mois" },
      ],
    };

    expect(questionAPreremplir([blocs])).toBe("CA net par mois");
  });

  it("coupe à 300 caractères, la limite du serveur, et garde 300 caractères entiers", async () => {
    const { questionAPreremplir } = await charger();

    expect(questionAPreremplir([{ type: "human", content: "x".repeat(300) }])).toHaveLength(300);
    expect(questionAPreremplir([{ type: "human", content: "x".repeat(450) }])).toHaveLength(300);
  });

  it.each([
    ["aucun message", [] as Message[]],
    ["un fil sans message de l'utilisateur", [{ type: "ai", content: "Bonjour" }] as Message[]],
  ])("rend une chaîne vide pour %s", async (_nom, messages) => {
    const { questionAPreremplir } = await charger();

    expect(questionAPreremplir(messages)).toBe("");
  });
});

describe("creerCertification", () => {
  it("préremplit la question à l'ouverture et n'envoie rien avant la validation", async () => {
    const { creerCertification } = await charger();
    const envoyer = vi.fn().mockResolvedValue(undefined);
    const certification = creerCertification(envoyer);

    certification.ouvrir("ca-par-ville", FIL);
    certification.modifier("Quel est le CA net par ville ?");

    expect(certification.question()).toBe("Quel est le CA net par ville ?");
    expect(certification.etat()).toEqual({ ouverte: true, erreur: null, enCours: false });
    expect(envoyer).not.toHaveBeenCalled();
  });

  it("préremplit avec le dernier message de l'utilisateur", async () => {
    const { creerCertification } = await charger();
    const certification = creerCertification(vi.fn());

    certification.ouvrir("ca-par-ville", FIL);

    expect(certification.question()).toBe("Et par ville ?");
  });

  it("valide : appelle envoyer une fois avec l'analyse et la question corrigée, puis ferme", async () => {
    const { creerCertification } = await charger();
    const envoyer = vi.fn().mockResolvedValue(undefined);
    const certification = creerCertification(envoyer);
    certification.ouvrir("ca-par-ville", FIL);
    certification.modifier("CA net par ville");

    await certification.valider();

    expect(envoyer).toHaveBeenCalledTimes(1);
    expect(envoyer).toHaveBeenCalledWith("ca-par-ville", "CA net par ville");
    expect(certification.etat()).toEqual({ ouverte: false, erreur: null, enCours: false });
  });

  it("annuler ferme sans rien envoyer", async () => {
    const { creerCertification } = await charger();
    const envoyer = vi.fn();
    const certification = creerCertification(envoyer);
    certification.ouvrir("ca-par-ville", FIL);

    certification.annuler();
    await certification.valider();

    expect(envoyer).not.toHaveBeenCalled();
    expect(certification.etat().ouverte).toBe(false);
  });

  it.each([
    ["vide", ""],
    ["faite d'espaces", "   "],
    ["de 301 caractères", "x".repeat(301)],
  ])("refuse une question %s sans appeler envoyer et reste ouverte", async (_nom, saisie) => {
    const { creerCertification } = await charger();
    const envoyer = vi.fn().mockResolvedValue(undefined);
    const certification = creerCertification(envoyer);
    certification.ouvrir("ca-par-ville", FIL);
    certification.modifier(saisie);

    await certification.valider();

    expect(envoyer).not.toHaveBeenCalled();
    expect(certification.etat().ouverte).toBe(true);
    expect(certification.etat().erreur).toMatch(/question/i);
  });

  it("accepte une question de 300 caractères", async () => {
    const { creerCertification } = await charger();
    const envoyer = vi.fn().mockResolvedValue(undefined);
    const certification = creerCertification(envoyer);
    certification.ouvrir("ca-par-ville", FIL);
    certification.modifier("x".repeat(300));

    await certification.valider();

    expect(envoyer).toHaveBeenCalledTimes(1);
  });

  it("un refus du serveur reste affiché dans la fenêtre ouverte, la saisie est gardée", async () => {
    const { creerCertification } = await charger();
    const refus = new Error("Analyse périmée : ca-par-ville.");
    const certification = creerCertification(vi.fn().mockRejectedValue(refus));
    certification.ouvrir("ca-par-ville", FIL);
    certification.modifier("Ma question");

    await certification.valider();

    expect(certification.etat()).toEqual({ ouverte: true, erreur: refus.message, enCours: false });
    expect(certification.question()).toBe("Ma question");
  });

  it("une seconde validation pendant l'envoi n'appelle pas envoyer une seconde fois", async () => {
    const { creerCertification } = await charger();
    let terminer: () => void = () => {};
    const envoyer = vi.fn().mockReturnValue(
      new Promise<void>((resolu) => {
        terminer = resolu;
      }),
    );
    const certification = creerCertification(envoyer);
    certification.ouvrir("ca-par-ville", FIL);

    const premiere = certification.valider();
    const seconde = certification.valider();
    expect(certification.etat().enCours).toBe(true);
    terminer();
    await Promise.all([premiere, seconde]);

    expect(envoyer).toHaveBeenCalledTimes(1);
    expect(certification.etat().enCours).toBe(false);
  });
});

describe("raisonDeLaRequete et estCertifiee", () => {
  it("rend la raison d'une requête cassée, rien pour une requête à jour ou à relancer", async () => {
    const { raisonDeLaRequete } = await charger();

    expect(raisonDeLaRequete(requete("a", "cassee", 'Colonne "surface" absente.'))).toBe(
      'Colonne "surface" absente.',
    );
    expect(raisonDeLaRequete(requete("b", "a_jour"))).toBeNull();
    expect(raisonDeLaRequete(requete("c", "a_relancer"))).toBeNull();
    expect(raisonDeLaRequete(requete("d"))).toBeNull();
  });

  it("une requête cassée reste certifiée, une analyse absente de la liste ne l'est pas", async () => {
    const { estCertifiee } = await charger();
    const liste = [requete("ca-par-ville", "a_jour"), requete("surfaces", "cassee", "raison")];

    expect(estCertifiee(liste, "ca-par-ville")).toBe(true);
    expect(estCertifiee(liste, "surfaces")).toBe(true);
    expect(estCertifiee(liste, "ca-par-mois")).toBe(false);
    expect(estCertifiee([], "ca-par-ville")).toBe(false);
  });
});

describe("retrait d'une certification", () => {
  it("la confirmation nomme la requête et dit que l'analyse reste", async () => {
    const { confirmationRetrait } = await charger();

    const { titre, perte } = confirmationRetrait(requete("ca-par-ville"));

    expect(titre).toContain("ca-par-ville");
    expect(perte).toMatch(/analyse/i);
  });

  it("demander n'appelle pas retirer ; annuler non plus", async () => {
    const { creerRetrait } = await charger();
    const retirer = vi.fn();
    const retrait = creerRetrait(retirer);
    const cible = requete("ca-par-ville");

    retrait.demander(cible);

    expect(retrait.enAttente()).toEqual(cible);
    expect(retirer).not.toHaveBeenCalled();
    retrait.annuler();
    expect(retrait.enAttente()).toBeNull();
    expect(retirer).not.toHaveBeenCalled();
  });

  it("confirmer retire la requête demandée, une seule fois, et ferme", async () => {
    const { creerRetrait } = await charger();
    const retirer = vi.fn().mockResolvedValue(undefined);
    const retrait = creerRetrait(retirer);
    const cible = requete("ca-par-ville");
    retrait.demander(cible);

    await retrait.confirmer();
    await retrait.confirmer();

    expect(retirer).toHaveBeenCalledTimes(1);
    expect(retirer).toHaveBeenCalledWith(cible);
    expect(retrait.enAttente()).toBeNull();
  });
});

describe("resumeRelance", () => {
  const relancees = (jour: number, cassees: number, aRelancer = 0) => [
    ...Array.from({ length: jour }, (_, i) => ({ id: `j${i}`, etat: "a_jour" as const })),
    ...Array.from({ length: cassees }, (_, i) => ({ id: `c${i}`, etat: "cassee" as const })),
    ...Array.from({ length: aRelancer }, (_, i) => ({ id: `r${i}`, etat: "a_relancer" as const })),
  ];

  it("dit 4 requêtes certifiées relancées, 1 cassée", async () => {
    const { resumeRelance } = await charger();

    expect(resumeRelance(relancees(4, 1))).toBe("4 requêtes certifiées relancées, 1 cassée");
  });

  it("s'accorde au pluriel des cassées et au singulier des relancées", async () => {
    const { resumeRelance } = await charger();

    expect(resumeRelance(relancees(1, 2))).toBe("1 requête certifiée relancée, 2 cassées");
  });

  it("n'écrit pas la partie cassée quand aucune ne l'est", async () => {
    const { resumeRelance } = await charger();

    expect(resumeRelance(relancees(3, 0))).toBe("3 requêtes certifiées relancées");
  });

  it("rend une chaîne vide quand aucune requête n'a été relancée", async () => {
    const { resumeRelance } = await charger();

    expect(resumeRelance([])).toBe("");
  });
});

describe("rubrique « Requêtes certifiées »", () => {
  it("est dans la liste des rubriques de la fenêtre", () => {
    expect([...IDS_RUBRIQUES] as string[]).toContain("requetes-certifiees");
  });
});
