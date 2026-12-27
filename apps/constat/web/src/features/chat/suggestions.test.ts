import { describe, expect, it, vi } from "vitest";
import {
  CLE_ETAT,
  ecrireEtat,
  lireEtat,
  type EtatInterface,
  type Stockage,
} from "../../lib/etatInterface";

// Spec 44 : questions de départ et suites après une réponse (logique pure du front, sans DOM).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/suggestions.ts` :
// - `MESSAGE_SANS_SOURCE` : "Dépose une source pour commencer" ;
// - `TEXTE_FAIRE_SUPPORT` : "Fais-en un support." ;
// - `MAX_SUITES` : 3 ;
// - `etatVideConversation({ aDesSources, propositions, actif })` :
//   - sans source (`aDesSources: false`) -> `{ mode: "sans_source", message: MESSAGE_SANS_SOURCE }`
//     (même quand le réglage `actif` est coupé : on invite toujours à déposer une source) ;
//   - avec sources, `actif: true` et des propositions -> `{ mode: "propositions", propositions }` ;
//   - sinon (`actif: false` ou propositions vides) -> `{ mode: "vide" }` ;
// - `clicProposition(proposition, { definirSaisie, envoyer })` : insère `proposition.texte` via
//   `definirSaisie` et n'appelle jamais `envoyer` ;
// - `suitesDuTour(etat)` : calcule jusqu'à 3 suites (`{ action, libelle, insertion? }`) depuis
//   l'état du dernier tour, dans l'ordre du tableau de la spec ; rend `[]` quand `enCours` est
//   vrai, dès la première frappe (`saisie.length > 0`) ou quand `actif` est faux ;
// - `clicSuite(suite, { definirSaisie, envoyer, ouvrir })` : pour `faire_support`, insère
//   "Fais-en un support." sans envoyer ni ouvrir ; pour toute autre suite, appelle `ouvrir(action)`
//   sans toucher la saisie ni envoyer ;
// - réglage sur le poste dans `lib/etatInterface.ts` : `proposerQuestions: boolean` (défaut `true`).
//
// Chargé à l'exécution par import dynamique : tant que `suggestions.ts` manque, ses tests échouent
// sans casser la compilation TypeScript (`tsc`).

type NatureSuggestion = "certifiee" | "metrique" | "gabarit" | "skill";

interface Suggestion {
  texte: string;
  nature: NatureSuggestion;
}

type EtatVide =
  | { mode: "sans_source"; message: string }
  | { mode: "propositions"; propositions: Suggestion[] }
  | { mode: "vide" };

type ActionSuite =
  | "faire_support"
  | "certifier"
  | "modifier_textes"
  | "voir_preuves"
  | "automatiser"
  | "voir_a_verifier"
  | "reessayer"
  | "voir_avertissement";

type ActionPanneau = Exclude<ActionSuite, "faire_support">;

interface Suite {
  action: ActionSuite;
  libelle: string;
  insertion?: string;
}

interface EtatDernierTour {
  enCours: boolean;
  saisie: string;
  actif: boolean;
  aAnalyse: boolean;
  aSupport: boolean;
  supportAVerifier: boolean;
  refusSansSuite: boolean;
  requeteAvecAvertissement: boolean;
}

interface ModuleSuggestions {
  MESSAGE_SANS_SOURCE: string;
  TEXTE_FAIRE_SUPPORT: string;
  MAX_SUITES: number;
  etatVideConversation: (entree: {
    aDesSources: boolean;
    propositions: readonly Suggestion[];
    actif: boolean;
  }) => EtatVide;
  clicProposition: (
    proposition: Pick<Suggestion, "texte">,
    cibles: { definirSaisie: (texte: string) => void; envoyer?: () => void },
  ) => void;
  suitesDuTour: (etat: EtatDernierTour) => Suite[];
  clicSuite: (
    suite: Suite,
    cibles: {
      definirSaisie: (texte: string) => void;
      envoyer?: () => void;
      ouvrir: (action: ActionPanneau) => void;
    },
  ) => void;
}

const CHEMIN = "./suggestions";

async function charger(): Promise<ModuleSuggestions> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleSuggestions;
}

const EXEMPLES: Suggestion[] = [
  { texte: "Comment évolue le CA par mois ?", nature: "gabarit" },
  { texte: "Quel est le CA par ville ?", nature: "gabarit" },
  { texte: "/bilan ca", nature: "skill" },
];

function tourBase(surcharge: Partial<EtatDernierTour> = {}): EtatDernierTour {
  return {
    enCours: false,
    saisie: "",
    actif: true,
    aAnalyse: false,
    aSupport: false,
    supportAVerifier: false,
    refusSansSuite: false,
    requeteAvecAvertissement: false,
    ...surcharge,
  };
}

function fauxStockage(initial: Record<string, string> = {}): Stockage {
  const contenu = new Map(Object.entries(initial));
  return {
    get length() {
      return contenu.size;
    },
    key: (index) => [...contenu.keys()][index] ?? null,
    getItem: (cle) => contenu.get(cle) ?? null,
    setItem: (cle, valeur) => void contenu.set(cle, valeur),
    removeItem: (cle) => void contenu.delete(cle),
  };
}

// --- 1. État vide et clic sur une proposition ---------------------------------------------------

describe("etatVideConversation", () => {
  // Bug attrapé : état vide sans source affichant la même phrase générique au lieu de
  // « Dépose une source pour commencer », ou affichant des propositions fantômes.
  it("invite à déposer une source quand le projet n'en a aucune", async () => {
    const { etatVideConversation, MESSAGE_SANS_SOURCE } = await charger();

    const etat = etatVideConversation({
      aDesSources: false,
      propositions: EXEMPLES,
      actif: true,
    });

    expect(MESSAGE_SANS_SOURCE).toBe("Dépose une source pour commencer");
    expect(etat).toEqual({ mode: "sans_source", message: "Dépose une source pour commencer" });
  });

  // Bug attrapé : couper les suggestions fait aussi disparaître l'invitation à déposer une source.
  it("garde l'invitation de dépôt sans source même avec le réglage coupé", async () => {
    const { etatVideConversation } = await charger();

    expect(etatVideConversation({ aDesSources: false, propositions: [], actif: false })).toEqual({
      mode: "sans_source",
      message: "Dépose une source pour commencer",
    });
  });

  // Bug attrapé : propositions jamais rendues ou modifiées en place.
  it("rend les propositions quand le projet a des sources et que le réglage est actif", async () => {
    const { etatVideConversation } = await charger();

    const etat = etatVideConversation({
      aDesSources: true,
      propositions: EXEMPLES,
      actif: true,
    });

    expect(etat).toEqual({ mode: "propositions", propositions: EXEMPLES });
  });

  // Bug attrapé : les propositions restent affichées alors que le réglage « Proposer des
  // questions » est coupé (critère Front 4).
  it("ne montre aucune proposition quand le réglage est coupé", async () => {
    const { etatVideConversation } = await charger();

    expect(
      etatVideConversation({ aDesSources: true, propositions: EXEMPLES, actif: false }),
    ).toEqual({ mode: "vide" });
  });

  // Bug attrapé : bloc de puces vide affiché quand le projet a des sources mais 0 proposition.
  it("rend l'état vide simple quand la liste de propositions est vide", async () => {
    const { etatVideConversation } = await charger();

    expect(etatVideConversation({ aDesSources: true, propositions: [], actif: true })).toEqual({
      mode: "vide",
    });
  });
});

describe("clicProposition", () => {
  // Bug attrapé : un clic sur une puce envoie directement le message à l'agent (hors périmètre :
  // l'utilisateur doit pouvoir corriger et valider ; critère Front 1).
  it("remplit la saisie avec le texte de la proposition sans envoyer", async () => {
    const { clicProposition } = await charger();
    const definirSaisie = vi.fn();
    const envoyer = vi.fn();

    clicProposition({ texte: "Comment évolue le CA par mois ?" }, { definirSaisie, envoyer });

    expect(definirSaisie).toHaveBeenCalledTimes(1);
    expect(definirSaisie).toHaveBeenCalledWith("Comment évolue le CA par mois ?");
    expect(envoyer).not.toHaveBeenCalled();
  });
});

// --- 2. Suites après une réponse ----------------------------------------------------------------

describe("suitesDuTour", () => {
  // Bug attrapé : mauvaises suites après une analyse sans support, ou ordre inversé (critère 2).
  it("propose « En faire un support » et « Certifier cette requête » après une analyse sans support", async () => {
    const { suitesDuTour, TEXTE_FAIRE_SUPPORT } = await charger();

    const suites = suitesDuTour(tourBase({ aAnalyse: true }));

    expect(TEXTE_FAIRE_SUPPORT).toBe("Fais-en un support.");
    expect(suites.map((s) => s.libelle)).toEqual([
      "En faire un support",
      "Certifier cette requête",
    ]);
    expect(suites.map((s) => s.action)).toEqual(["faire_support", "certifier"]);
    expect(suites[0]?.insertion).toBe("Fais-en un support.");
    expect(suites[1]?.insertion).toBeUndefined();
  });

  // Bug attrapé : après un support publié, les suites d'analyse restent en tête au lieu des trois
  // suites du support (un support est toujours précédé d'analyses ; critère 2).
  it("propose les trois suites du support après un support publié", async () => {
    const { suitesDuTour } = await charger();

    const suites = suitesDuTour(tourBase({ aAnalyse: true, aSupport: true }));

    expect(suites.map((s) => s.libelle)).toEqual([
      "Modifier les textes",
      "Voir les preuves",
      "Automatiser",
    ]);
    expect(suites.map((s) => s.action)).toEqual(["modifier_textes", "voir_preuves", "automatiser"]);
    expect(suites.every((s) => s.insertion === undefined)).toBe(true);
  });

  // Bug attrapé : « Voir ce qui est à vérifier » toujours coupé au-delà de la 3e position dès
  // qu'un support est publié, alors que le support porte des avertissements ou un sens à vérifier.
  it("inclut « Voir ce qui est à vérifier » pour un support avec avertissements ou sens à vérifier, sous trois suites", async () => {
    const { suitesDuTour, MAX_SUITES } = await charger();

    const suites = suitesDuTour(
      tourBase({ aAnalyse: true, aSupport: true, supportAVerifier: true }),
    );

    expect(MAX_SUITES).toBe(3);
    expect(suites.length).toBeLessThanOrEqual(3);
    expect(suites.some((s) => s.libelle === "Voir ce qui est à vérifier")).toBe(true);
    expect(suites.some((s) => s.action === "voir_a_verifier")).toBe(true);
  });

  // Bug attrapé : « Réessayer » manquant après un refus d'outil sans suite, ou affiché quand le
  // refus a été suivi d'une réussite.
  it("propose « Réessayer » seulement quand un refus d'outil est resté sans suite", async () => {
    const { suitesDuTour } = await charger();

    const avecRefus = suitesDuTour(tourBase({ refusSansSuite: true }));
    expect(avecRefus.map((s) => s.libelle)).toEqual(["Réessayer"]);
    expect(avecRefus.map((s) => s.action)).toEqual(["reessayer"]);

    // Cas voisin où la règle se tait à raison : réponse textuelle simple, aucun refus sans suite.
    expect(suitesDuTour(tourBase())).toEqual([]);
  });

  // Bug attrapé : « Voir l'avertissement » manquant après une requête à avertissement (spec 28).
  it("ajoute « Voir l'avertissement » après une analyse avec avertissement", async () => {
    const { suitesDuTour } = await charger();

    const suites = suitesDuTour(tourBase({ aAnalyse: true, requeteAvecAvertissement: true }));

    expect(suites.map((s) => s.libelle)).toEqual([
      "En faire un support",
      "Certifier cette requête",
      "Voir l'avertissement",
    ]);
    expect(suites.map((s) => s.action)).toEqual([
      "faire_support",
      "certifier",
      "voir_avertissement",
    ]);
  });

  // Bug attrapé : plus de 3 suites affichées en cumul de conditions, ou ordre du tableau non suivi.
  it("plafonne à trois suites dans l'ordre du tableau", async () => {
    const { suitesDuTour } = await charger();

    const suites = suitesDuTour(
      tourBase({
        aAnalyse: true,
        refusSansSuite: true,
        requeteAvecAvertissement: true,
      }),
    );

    expect(suites.map((s) => s.libelle)).toEqual([
      "En faire un support",
      "Certifier cette requête",
      "Réessayer",
    ]);
  });

  // Bug attrapé : suites visibles pendant le streaming d'un tour (critère Front 3).
  it("ne rend aucune suite pendant un tour en cours", async () => {
    const { suitesDuTour } = await charger();

    expect(suitesDuTour(tourBase({ enCours: true, aAnalyse: true, aSupport: true }))).toEqual([]);
  });

  // Bug attrapé : suites encore affichées après la première frappe, ou `trim()` qui ignore un
  // espace tapé (critère Front 3).
  it.each(["a", " ", "/bilan"])(
    "fait disparaître les suites dès la première frappe (%j)",
    async (saisie) => {
      const { suitesDuTour } = await charger();

      expect(suitesDuTour(tourBase({ aAnalyse: true, saisie }))).toEqual([]);
      expect(suitesDuTour(tourBase({ aSupport: true, saisie }))).toEqual([]);
    },
  );

  // Bug attrapé : suites encore affichées quand le réglage « Proposer des questions » est coupé
  // (critère Front 4).
  it("ne rend aucune suite quand le réglage est coupé", async () => {
    const { suitesDuTour } = await charger();

    expect(suitesDuTour(tourBase({ actif: false, aAnalyse: true }))).toEqual([]);
    expect(suitesDuTour(tourBase({ actif: false, aSupport: true }))).toEqual([]);
    expect(suitesDuTour(tourBase({ actif: false, refusSansSuite: true }))).toEqual([]);
  });
});

// --- 3. Action au clic sur une suite ------------------------------------------------------------

describe("clicSuite", () => {
  // Bug attrapé : « En faire un support » envoie directement le message ou insère un autre texte.
  it("insère « Fais-en un support. » sans envoyer pour « En faire un support »", async () => {
    const { clicSuite } = await charger();
    const definirSaisie = vi.fn();
    const envoyer = vi.fn();
    const ouvrir = vi.fn();

    clicSuite(
      {
        action: "faire_support",
        libelle: "En faire un support",
        insertion: "Fais-en un support.",
      },
      { definirSaisie, envoyer, ouvrir },
    );

    expect(definirSaisie).toHaveBeenCalledTimes(1);
    expect(definirSaisie).toHaveBeenCalledWith("Fais-en un support.");
    expect(envoyer).not.toHaveBeenCalled();
    expect(ouvrir).not.toHaveBeenCalled();
  });

  // Bug attrapé : une suite de panneau/boîte envoie un message à l'agent ou écrase la saisie.
  it.each<[ActionPanneau, string]>([
    ["certifier", "Certifier cette requête"],
    ["modifier_textes", "Modifier les textes"],
    ["voir_preuves", "Voir les preuves"],
    ["automatiser", "Automatiser"],
    ["voir_a_verifier", "Voir ce qui est à vérifier"],
    ["reessayer", "Réessayer"],
    ["voir_avertissement", "Voir l'avertissement"],
  ])("ouvre le panneau ou la boîte sans rien envoyer pour %s", async (action, libelle) => {
    const { clicSuite } = await charger();
    const definirSaisie = vi.fn();
    const envoyer = vi.fn();
    const ouvrir = vi.fn();

    clicSuite({ action, libelle }, { definirSaisie, envoyer, ouvrir });

    expect(ouvrir).toHaveBeenCalledTimes(1);
    expect(ouvrir).toHaveBeenCalledWith(action);
    expect(definirSaisie).not.toHaveBeenCalled();
    expect(envoyer).not.toHaveBeenCalled();
  });
});

// --- 4. Réglage sur le poste (« Proposer des questions », défaut oui) ---------------------------

type EtatAvecSuggestions = EtatInterface & { proposerQuestions?: unknown };

describe("réglage proposerQuestions dans etatInterface", () => {
  // Bug attrapé : réglage absent de `EtatInterface` ou défaut à faux au lieu de vrai.
  it("vaut true par défaut sur un poste neuf", () => {
    const etat = lireEtat(fauxStockage()) as EtatAvecSuggestions;

    expect(etat.proposerQuestions).toBe(true);
  });

  // Bug attrapé : couper le réglage n'est pas conservé à la réouverture de l'interface.
  it("conserve la valeur false après écriture et relecture", () => {
    const stockage = fauxStockage();
    const initial = lireEtat(stockage) as EtatAvecSuggestions;

    ecrireEtat(stockage, { ...initial, proposerQuestions: false } as EtatInterface);

    const relu = lireEtat(stockage) as EtatAvecSuggestions;
    expect(relu.proposerQuestions).toBe(false);
  });

  // Bug attrapé : une valeur corrompue dans localStorage casse le booléen au lieu de retomber à true.
  it("retombe à true si la valeur stockée n'est pas un booléen", () => {
    const stockage = fauxStockage({
      [CLE_ETAT]: JSON.stringify({ version: 1, proposerQuestions: "non" }),
    });

    const etat = lireEtat(stockage) as EtatAvecSuggestions;
    expect(etat.proposerQuestions).toBe(true);
  });
});
