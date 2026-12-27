import { describe, expect, it, vi } from "vitest";

// Spec 54, interface : mention d'une étape élaguée, bandeau de relais et création du fil neuf
// (métadonnées `relais` et `suite_de`, saisie vide), liens « Suite de » / « Poursuivie dans »,
// et affichage du budget en dollars ou en tokens avec la taille du contexte du dernier appel.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/compaction.ts` :
// - `presentationEtapeElaguee(etape, elagues)` : `{ mention }` ; pose
//   `mention: "non renvoyée au modèle"` si `etape.id` est dans `elagues`, `null` sinon ;
// - `bandeauRelais(etat)` : `{ texte, motif } | null`, où `texte` est la phrase de la spec
//   (« Cette conversation devient longue. Poursuivre dans une nouvelle conversation ») et `motif`
//   vaut `"contexte"`, `"budget_proche"` ou `"budget_atteint"`. Apparaît si `tailleContexte`
//   dépasse `seuilRelais` (60 000 par défaut), ou si le budget (en coût quand un prix est connu,
//   sinon en tokens) est consommé à 90 % ou atteint ; `null` sinon ;
// - `poursuivreAvecRelais({ projet, filQuitte, titreFil, relais, creerFil })` : crée le fil neuf
//   en passant `{ projet, titre, relais, suite_de: filQuitte }` à `creerFil`, et rend
//   `{ fil, saisie: "" }` (saisie vide, remplace le brouillon prérempli de la spec 09) ;
// - `liensDeRelais(filCourant, fils)` : `{ precedent, suivants }` ; pour un fil neuf (`suite_de`),
//   `precedent` vaut `{ id, libelle: "Suite de <titre>" }` ; pour un fil quitté (d'autres fils ont
//   `suite_de === filCourant.id`), `suivants` liste `{ id, libelle: "Poursuivie dans <titre>" }` ;
// - `texteBudgetFil({ usage, budgetCout, tokens, budgetTokens, tailleContexte })` : affiche le
//   budget en dollars (« 0,42 $ sur 2 $ ») quand un prix est connu (`usage.origine !== "inconnu"`
//   et `usage.cout != null`), en tokens (« N sur M tokens ») sinon, et ajoute la taille du contexte
//   du dernier appel quand `tailleContexte` est positive.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface PresentationEtape {
  mention: string | null;
}

interface EtatBandeau {
  tailleContexte?: number;
  seuilRelais?: number;
  tokens?: number;
  budgetTokens?: number;
  cout?: number | null;
  origineCout?: "rapporte" | "estime" | "inconnu";
  budgetCout?: number | null;
}

interface BandeauRelais {
  texte: string;
  motif: "contexte" | "budget_proche" | "budget_atteint";
}

interface MetadonneesRelais {
  projet: string;
  titre: string;
  relais: string;
  suite_de: string;
}

interface FilResume {
  id: string;
  titre: string;
  suite_de?: string | null;
}

interface LienFil {
  id: string;
  libelle: string;
}

interface UsageFil {
  cout: number | null;
  origine: "rapporte" | "estime" | "inconnu";
}

interface ModuleCompaction {
  presentationEtapeElaguee: (
    etape: { id: string; resultat: string },
    elagues: readonly string[] | undefined,
  ) => PresentationEtape;
  bandeauRelais: (etat: EtatBandeau) => BandeauRelais | null;
  poursuivreAvecRelais: (options: {
    projet: string;
    filQuitte: string;
    titreFil: string;
    relais: string;
    creerFil: (metadata: MetadonneesRelais) => Promise<string>;
  }) => Promise<{ fil: string; saisie: string }>;
  liensDeRelais: (
    filCourant: { id: string; suite_de?: string | null },
    fils: readonly FilResume[],
  ) => { precedent: LienFil | null; suivants: LienFil[] };
  texteBudgetFil: (etat: {
    usage?: UsageFil;
    budgetCout?: number | null;
    tokens: number;
    budgetTokens?: number;
    tailleContexte?: number;
  }) => string;
}

const CHEMIN = "./compaction";

async function charger(): Promise<ModuleCompaction> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleCompaction>;
  return module as ModuleCompaction;
}

/** Les espaces insécables d'`Intl` se comparent comme des espaces ordinaires. */
function plat(texte: string): string {
  return texte.replace(/\s/g, " ");
}

const PHRASE_BANDEAU =
  "Cette conversation devient longue. Poursuivre dans une nouvelle conversation";

describe("presentationEtapeElaguee", () => {
  // Bug attrapé : une étape élaguée omet la mention « non renvoyée au modèle ».
  it("ajoute « non renvoyée au modèle » si l'étape est élaguée", async () => {
    const { presentationEtapeElaguee } = await charger();

    const sortie = presentationEtapeElaguee(
      { id: "call-01", resultat: "ville,ca\nParis,420\nLyon,310" },
      ["call-01", "call-02"],
    );

    expect(sortie.mention).toBe("non renvoyée au modèle");
  });

  // Bug attrapé : toutes les étapes portent la mention dès qu'un autre appel a été élagué, ou un
  // fil ancien sans `elagues` fait lever.
  it("ne met aucune mention pour une étape non élaguée ou sans liste d'élagués", async () => {
    const { presentationEtapeElaguee } = await charger();

    expect(presentationEtapeElaguee({ id: "call-09", resultat: "Paris,420" }, ["call-01"])).toEqual(
      { mention: null },
    );
    expect(presentationEtapeElaguee({ id: "call-09", resultat: "Paris,420" }, undefined)).toEqual({
      mention: null,
    });
  });
});

describe("bandeauRelais", () => {
  // Bug attrapé : le bandeau ne s'affiche pas quand `taille_contexte` dépasse le seuil de relais.
  it("apparaît quand la taille du contexte dépasse SEUIL_RELAIS_TOKENS", async () => {
    const { bandeauRelais } = await charger();

    const bandeau = bandeauRelais({
      tailleContexte: 60_001,
      seuilRelais: 60_000,
      tokens: 80_000,
      budgetTokens: 300_000,
    });

    expect(bandeau).not.toBeNull();
    expect(bandeau?.texte).toBe(PHRASE_BANDEAU);
    expect(bandeau?.motif).toBe("contexte");
  });

  // Bug attrapé : le seuil de 90 % du budget en coût ne déclenche pas le bandeau, ou se déclenche
  // trop tôt (ex. à 80 %).
  it("apparaît à 90 % du budget en coût et reste absent juste dessous", async () => {
    const { bandeauRelais } = await charger();

    expect(
      bandeauRelais({
        tailleContexte: 25_000,
        cout: 1.79,
        origineCout: "estime",
        budgetCout: 2.0,
        tokens: 295_000,
        budgetTokens: 300_000,
      }),
    ).toBeNull();

    const proche = bandeauRelais({
      tailleContexte: 25_000,
      cout: 1.8,
      origineCout: "estime",
      budgetCout: 2.0,
    });
    expect(proche?.texte).toBe(PHRASE_BANDEAU);
    expect(proche?.motif).toBe("budget_proche");

    const atteint = bandeauRelais({
      tailleContexte: 25_000,
      cout: 2.0,
      origineCout: "rapporte",
      budgetCout: 2.0,
    });
    expect(atteint?.texte).toBe(PHRASE_BANDEAU);
    expect(atteint?.motif).toBe("budget_atteint");
  });

  // Bug attrapé : sans prix connu (`inconnu`), le bandeau ignore les 90 % du budget en tokens.
  it("apparaît à 90 % du budget en tokens quand le coût est inconnu", async () => {
    const { bandeauRelais } = await charger();

    expect(
      bandeauRelais({
        tailleContexte: 20_000,
        cout: null,
        origineCout: "inconnu",
        tokens: 269_999,
        budgetTokens: 300_000,
      }),
    ).toBeNull();

    const proche = bandeauRelais({
      tailleContexte: 20_000,
      cout: null,
      origineCout: "inconnu",
      tokens: 270_000,
      budgetTokens: 300_000,
    });
    expect(proche?.texte).toBe(PHRASE_BANDEAU);
    expect(proche?.motif).toBe("budget_proche");

    const atteint = bandeauRelais({
      tailleContexte: 20_000,
      cout: null,
      origineCout: "inconnu",
      tokens: 300_000,
      budgetTokens: 300_000,
    });
    expect(atteint?.texte).toBe(PHRASE_BANDEAU);
    expect(atteint?.motif).toBe("budget_atteint");
  });

  // Bug attrapé : le bandeau s'affiche sur un fil neuf ou sur un fil ancien sans budget connu.
  it("reste absent quand tout est sous les seuils ou inconnu", async () => {
    const { bandeauRelais } = await charger();

    expect(bandeauRelais({})).toBeNull();
    expect(bandeauRelais({ tailleContexte: 60_000, seuilRelais: 60_000 })).toBeNull();
  });
});

describe("poursuivreAvecRelais", () => {
  // Bug attrapé : « Poursuivre » omet `relais` ou `suite_de` des métadonnées, ou préremplit encore
  // la saisie avec l'ancien brouillon de la spec 09.
  it("crée un fil neuf avec les métadonnées relais et suite_de, et laisse la saisie vide", async () => {
    const { poursuivreAvecRelais } = await charger();
    const creerFil = vi.fn().mockResolvedValue("fil-neuf-42");
    const texteRelais = "Suite de la conversation « Bilan T3 » (2026-12-05).";

    const resultat = await poursuivreAvecRelais({
      projet: "ventes",
      filQuitte: "fil-ancien-1",
      titreFil: "Bilan T3",
      relais: texteRelais,
      creerFil,
    });

    expect(creerFil).toHaveBeenCalledTimes(1);
    const meta = creerFil.mock.calls[0]?.[0];
    expect(meta?.projet).toBe("ventes");
    expect(meta?.titre.trim()).not.toBe("");
    expect(meta?.relais).toBe(texteRelais);
    expect(meta?.suite_de).toBe("fil-ancien-1");
    expect(resultat).toEqual({ fil: "fil-neuf-42", saisie: "" });
  });
});

describe("liensDeRelais", () => {
  const fils: FilResume[] = [
    { id: "fil-1", titre: "Analyse des ventes T3" },
    { id: "fil-2", titre: "Suite T3 par canal", suite_de: "fil-1" },
    { id: "fil-3", titre: "Autre sujet" },
  ];

  // Bug attrapé : le fil neuf n'affiche pas « Suite de <titre> » ou le fil quitté n'affiche pas
  // « Poursuivie dans <titre> ».
  it("affiche « Suite de <titre> » sur le fil neuf et « Poursuivie dans <titre> » sur le fil quitté", async () => {
    const { liensDeRelais } = await charger();

    const surNeuf = liensDeRelais({ id: "fil-2", suite_de: "fil-1" }, fils);
    expect(surNeuf.precedent).toEqual({
      id: "fil-1",
      libelle: "Suite de Analyse des ventes T3",
    });
    expect(surNeuf.suivants).toEqual([]);

    const surQuitte = liensDeRelais({ id: "fil-1" }, fils);
    expect(surQuitte.precedent).toBeNull();
    expect(surQuitte.suivants).toEqual([
      { id: "fil-2", libelle: "Poursuivie dans Suite T3 par canal" },
    ]);
  });

  // Bug attrapé : un fil ordinaire ou un fil dont le parent a été supprimé affiche « undefined ».
  it("ne rend rien pour un fil indépendant ou si le fil quitté n'existe plus", async () => {
    const { liensDeRelais } = await charger();

    expect(liensDeRelais({ id: "fil-3" }, fils)).toEqual({ precedent: null, suivants: [] });
    expect(liensDeRelais({ id: "fil-orphelin", suite_de: "fil-supprime" }, fils)).toEqual({
      precedent: null,
      suivants: [],
    });
  });
});

describe("texteBudgetFil", () => {
  // Bug attrapé : le budget s'affiche en tokens même quand le prix du modèle est connu, ou omet la
  // taille du contexte du dernier appel.
  it("affiche le budget en dollars quand un prix est connu, et la taille du contexte", async () => {
    const { texteBudgetFil } = await charger();

    const texte = plat(
      texteBudgetFil({
        usage: { cout: 0.42, origine: "estime" },
        budgetCout: 2,
        tokens: 18_500,
        budgetTokens: 300_000,
        tailleContexte: 14_200,
      }),
    );

    expect(texte).toContain("0,42 $ sur 2 $");
    expect(texte).not.toContain("300 000 tokens");
    expect(texte).toContain("14 200");
  });

  // Bug attrapé : un modèle sans prix (`inconnu`) affiche « null $ » ou « 0 $ » au lieu des tokens.
  it("affiche le budget en tokens quand aucun prix n'est connu", async () => {
    const { texteBudgetFil } = await charger();

    const inconnu = plat(
      texteBudgetFil({
        usage: { cout: null, origine: "inconnu" },
        budgetCout: 2,
        tokens: 12_345,
        budgetTokens: 300_000,
        tailleContexte: 9_800,
      }),
    );
    expect(inconnu).toContain("12 345 sur 300 000 tokens");
    expect(inconnu).not.toContain("$");
    expect(inconnu).toContain("9 800");

    // Fil ancien sans `usage` ni `tailleContexte`.
    const ancien = plat(texteBudgetFil({ tokens: 4500, budgetTokens: 300_000 }));
    expect(ancien).toContain("4 500 sur 300 000 tokens");
    expect(ancien).not.toContain("$");
  });
});
