import { describe, expect, it } from "vitest";

// Spec 09, « État d'interface en un seul endroit » et « Brouillon par fil » : un module garde ce
// que l'interface retient sur le poste, sous la clé versionnée `constat:interface:v1`.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `lib/etatInterface.ts`, qui
// reçoit le stockage en argument (un `Storage` du navigateur, ou un faux) :
// - `CLE_ETAT` : "constat:interface:v1" ;
// - `lireEtat(stockage)` rend un `EtatInterface`, jamais d'exception, valeurs par défaut pour
//   tout ce qui manque ou est illisible. Champs : `largeurSupport` (nombre | null), `sections`
//   (id de section -> ouverte ?), `dernierProjet` (id | null), `derniereRubrique` (id | null),
//   `brouillons` (clé de brouillon -> texte), `affichageEtapes` ("resumer" par défaut | "tout") ;
// - `ecrireEtat(stockage, etat)` ; un stockage qui lève (quota, navigation privée) ne fait pas
//   lever ;
// - `reprendreAnciennesCles(stockage)` : reprend une fois `constat:section:<id>` ("1"/"0"),
//   `constat:dernier-projet` et `constat:parametres:rubrique` dans l'état, puis retire ces clés ;
// - `cleBrouillon({ threadId, projet })` : une clé par fil, et une par projet pour « nouvelle
//   conversation » (`threadId` nul) ;
// - `lireBrouillon(etat, cle)` : le texte, `""` sans brouillon ;
// - `ecrireBrouillon(etat, cle, texte)` : rend un nouvel état ; un texte vide retire le brouillon.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface EtatInterface {
  largeurSupport: number | null;
  sections: Record<string, boolean>;
  dernierProjet: string | null;
  derniereRubrique: string | null;
  brouillons: Record<string, string>;
  affichageEtapes: "resumer" | "tout";
  // Spec 48 : le thème de l'interface rejoint l'état (« systeme » par défaut).
  theme: "clair" | "sombre" | "systeme";
  // Spec 43 : les dix derniers objets ouverts dans la palette (`[]` par défaut).
  recents: string[];
  // Spec 49 : notifier la fin d'un tour hors focus (`false` par défaut, « Ne pas notifier »).
  notifications: boolean;
  proposerQuestions: boolean;
}
interface Stockage {
  readonly length: number;
  key: (index: number) => string | null;
  getItem: (cle: string) => string | null;
  setItem: (cle: string, valeur: string) => void;
  removeItem: (cle: string) => void;
}
interface ModuleEtat {
  CLE_ETAT: string;
  lireEtat: (stockage: Stockage) => EtatInterface;
  ecrireEtat: (stockage: Stockage, etat: EtatInterface) => void;
  reprendreAnciennesCles: (stockage: Stockage) => void;
  cleBrouillon: (portee: { threadId: string | null; projet: string }) => string;
  lireBrouillon: (etat: EtatInterface, cle: string) => string;
  ecrireBrouillon: (etat: EtatInterface, cle: string, texte: string) => EtatInterface;
}

const CHEMIN = "./etatInterface";

async function charger(): Promise<ModuleEtat> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleEtat;
}

function faux(initial: Record<string, string> = {}): Stockage & { contenu: Map<string, string> } {
  const contenu = new Map(Object.entries(initial));
  return {
    contenu,
    get length() {
      return contenu.size;
    },
    key: (index) => [...contenu.keys()][index] ?? null,
    getItem: (cle) => contenu.get(cle) ?? null,
    setItem: (cle, valeur) => void contenu.set(cle, valeur),
    removeItem: (cle) => void contenu.delete(cle),
  };
}

const PAR_DEFAUT: EtatInterface = {
  largeurSupport: null,
  sections: {},
  dernierProjet: null,
  derniereRubrique: null,
  brouillons: {},
  affichageEtapes: "resumer",
  theme: "systeme",
  recents: [],
  notifications: false,
  proposerQuestions: true,
};

describe("lireEtat", () => {
  // Bug attrapé : un poste neuf (rien de stocké) lève, ou démarre en « Tout montrer ».
  it("rend les valeurs par défaut quand rien n'est stocké", async () => {
    const { lireEtat } = await charger();

    expect(lireEtat(faux())).toEqual(PAR_DEFAUT);
  });

  // Bug attrapé : l'état écrit ne se relit pas à l'identique (champ oublié).
  it("relit ce que ecrireEtat a écrit", async () => {
    const { lireEtat, ecrireEtat, CLE_ETAT } = await charger();
    const stockage = faux();
    const etat: EtatInterface = {
      largeurSupport: 480,
      sections: { sources: false, memoire: true },
      dernierProjet: "ventes",
      derniereRubrique: "marque",
      brouillons: { "fil:abc": "plutôt par trimestre" },
      affichageEtapes: "tout",
      theme: "sombre",
      recents: ["projet:ventes"],
      notifications: true,
      proposerQuestions: false,
    };

    ecrireEtat(stockage, etat);

    expect(stockage.contenu.has(CLE_ETAT)).toBe(true);
    expect(lireEtat(stockage)).toEqual(etat);
  });

  // Bug attrapé : la clé n'est pas versionnée, une version future écrase silencieusement celle-ci.
  it("garde l'état sous la clé constat:interface:v1", async () => {
    const { CLE_ETAT } = await charger();

    expect(CLE_ETAT).toBe("constat:interface:v1");
  });

  // Bug attrapé : un JSON cassé dans le stockage fait lever l'interface au démarrage.
  it("ignore une valeur qui n'est pas du JSON", async () => {
    const { lireEtat, CLE_ETAT } = await charger();

    expect(lireEtat(faux({ [CLE_ETAT]: "{pas du json" }))).toEqual(PAR_DEFAUT);
  });

  // Bug attrapé : une valeur écrite par une autre version est lue comme si elle était de celle-ci.
  it("ignore une valeur d'une autre version", async () => {
    const { lireEtat, CLE_ETAT } = await charger();
    const autre = JSON.stringify({ version: 2, dernierProjet: "ventes", affichageEtapes: "tout" });

    expect(lireEtat(faux({ [CLE_ETAT]: autre }))).toEqual(PAR_DEFAUT);
  });

  // Bug attrapé : un champ du mauvais type (à la main, ou d'un ancien format) casse le rendu.
  it("remplace un champ de mauvais type par sa valeur par défaut", async () => {
    const { lireEtat, ecrireEtat, CLE_ETAT } = await charger();
    const bon = faux();
    ecrireEtat(bon, { ...PAR_DEFAUT, dernierProjet: "ventes" });
    const brut = JSON.parse(bon.contenu.get(CLE_ETAT) ?? "{}") as Record<string, unknown>;
    brut.largeurSupport = "large";
    brut.affichageEtapes = "tout-le-temps";
    brut.brouillons = ["pas", "un", "objet"];

    const etat = lireEtat(faux({ [CLE_ETAT]: JSON.stringify(brut) }));

    expect(etat.largeurSupport).toBeNull();
    expect(etat.affichageEtapes).toBe("resumer");
    expect(etat.brouillons).toEqual({});
  });

  // Bug attrapé : `null`, un nombre ou un tableau à la racine lèvent à la lecture d'un champ.
  it.each(["null", "42", "[]", '"texte"'])("ignore la valeur %s", async (brut) => {
    const { lireEtat, CLE_ETAT } = await charger();

    expect(lireEtat(faux({ [CLE_ETAT]: brut }))).toEqual(PAR_DEFAUT);
  });

  // Bug attrapé : un stockage indisponible (navigation privée) fait lever la lecture.
  it("rend les valeurs par défaut quand le stockage lève", async () => {
    const { lireEtat } = await charger();
    const casse = {
      ...faux(),
      getItem: () => {
        throw new Error("SecurityError");
      },
    };

    expect(lireEtat(casse)).toEqual(PAR_DEFAUT);
  });
});

describe("ecrireEtat", () => {
  // Bug attrapé : un stockage plein ou interdit fait lever l'écriture au milieu d'un clic.
  it("ne lève pas quand le stockage refuse l'écriture", async () => {
    const { ecrireEtat } = await charger();
    const casse = {
      ...faux(),
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
    };

    expect(() => ecrireEtat(casse, PAR_DEFAUT)).not.toThrow();
  });
});

describe("reprendreAnciennesCles", () => {
  const ANCIENNES = {
    "constat:section:sources": "0",
    "constat:section:memoire": "1",
    "constat:dernier-projet": "ventes",
    "constat:parametres:rubrique": "marque",
  };

  // Bug attrapé : les réglages d'avant (dernier projet, rubrique, sections) sont perdus au
  // passage à l'état unique.
  it("reprend les trois anciennes clés dans l'état", async () => {
    const { reprendreAnciennesCles, lireEtat } = await charger();
    const stockage = faux(ANCIENNES);

    reprendreAnciennesCles(stockage);

    const etat = lireEtat(stockage);
    expect(etat.dernierProjet).toBe("ventes");
    expect(etat.derniereRubrique).toBe("marque");
    expect(etat.sections).toEqual({ sources: false, memoire: true });
  });

  // Bug attrapé : les anciennes clés restent, deux sources de vérité qui divergent.
  it("retire les anciennes clés après les avoir reprises", async () => {
    const { reprendreAnciennesCles } = await charger();
    const stockage = faux({ ...ANCIENNES, "constat:autre": "garde" });

    reprendreAnciennesCles(stockage);

    for (const cle of Object.keys(ANCIENNES)) expect(stockage.contenu.has(cle)).toBe(false);
    expect(stockage.contenu.get("constat:autre")).toBe("garde");
  });

  // Bug attrapé : la reprise se refait à chaque lancement et écrase les choix faits depuis.
  it("ne reprend qu'une fois : une seconde reprise ne change rien", async () => {
    const { reprendreAnciennesCles, lireEtat, ecrireEtat } = await charger();
    const stockage = faux(ANCIENNES);
    reprendreAnciennesCles(stockage);
    ecrireEtat(stockage, { ...lireEtat(stockage), dernierProjet: "budget" });
    // Une ancienne version de l'interface, encore ouverte, réécrit son ancienne clé.
    stockage.setItem("constat:dernier-projet", "ventes");

    reprendreAnciennesCles(stockage);

    expect(lireEtat(stockage).dernierProjet).toBe("budget");
  });

  // Bug attrapé : la reprise écrase l'état déjà écrit (v1) par d'anciennes clés restantes.
  it("ne remplace pas une valeur déjà présente dans l'état", async () => {
    const { reprendreAnciennesCles, lireEtat, ecrireEtat } = await charger();
    const stockage = faux();
    ecrireEtat(stockage, { ...PAR_DEFAUT, dernierProjet: "budget", derniereRubrique: "cles" });
    stockage.setItem("constat:dernier-projet", "ventes");
    stockage.setItem("constat:parametres:rubrique", "marque");

    reprendreAnciennesCles(stockage);

    const etat = lireEtat(stockage);
    expect(etat.dernierProjet).toBe("budget");
    expect(etat.derniereRubrique).toBe("cles");
  });

  // Bug attrapé : sans ancienne clé, la reprise écrit un état vide qui masque la suite.
  it("sans ancienne clé laisse l'état par défaut", async () => {
    const { reprendreAnciennesCles, lireEtat } = await charger();
    const stockage = faux();

    reprendreAnciennesCles(stockage);

    expect(lireEtat(stockage)).toEqual(PAR_DEFAUT);
  });
});

describe("brouillons", () => {
  // Bug attrapé : un brouillon tapé dans un fil apparaît dans un autre (une seule clé pour tous).
  it("garde le brouillon d'un fil et ne le montre pas dans un autre", async () => {
    const { cleBrouillon, ecrireBrouillon, lireBrouillon } = await charger();
    const a = cleBrouillon({ threadId: "fil-a", projet: "ventes" });
    const b = cleBrouillon({ threadId: "fil-b", projet: "ventes" });

    const etat = ecrireBrouillon(PAR_DEFAUT, a, "plutôt par trimestre");

    expect(lireBrouillon(etat, a)).toBe("plutôt par trimestre");
    expect(lireBrouillon(etat, b)).toBe("");
  });

  // Bug attrapé : le brouillon d'un fil réapparaît dans « nouvelle conversation » du projet, ou
  // le brouillon d'un projet dans un autre projet.
  it("sépare « nouvelle conversation » d'un projet, des fils et des autres projets", async () => {
    const { cleBrouillon, ecrireBrouillon, lireBrouillon } = await charger();
    const neuve = cleBrouillon({ threadId: null, projet: "ventes" });
    const autreProjet = cleBrouillon({ threadId: null, projet: "budget" });
    const fil = cleBrouillon({ threadId: "fil-a", projet: "ventes" });

    const etat = ecrireBrouillon(PAR_DEFAUT, neuve, "brouillon neuf");

    expect(lireBrouillon(etat, neuve)).toBe("brouillon neuf");
    expect(lireBrouillon(etat, autreProjet)).toBe("");
    expect(lireBrouillon(etat, fil)).toBe("");
  });

  // Bug attrapé : un identifiant de fil égal à un identifiant de projet partage le brouillon.
  it("ne confond pas un fil et un projet portant le même identifiant", async () => {
    const { cleBrouillon } = await charger();

    expect(cleBrouillon({ threadId: "x", projet: "p" })).not.toBe(
      cleBrouillon({ threadId: null, projet: "x" }),
    );
  });

  // Bug attrapé : « Envoyer le vide » laisse une entrée vide qui grossit l'état sans fin.
  it("retire le brouillon quand le texte devient vide", async () => {
    const { cleBrouillon, ecrireBrouillon, lireBrouillon } = await charger();
    const cle = cleBrouillon({ threadId: "fil-a", projet: "ventes" });
    const avec = ecrireBrouillon(PAR_DEFAUT, cle, "à envoyer");

    const vide = ecrireBrouillon(avec, cle, "");

    expect(lireBrouillon(vide, cle)).toBe("");
    expect(Object.keys(vide.brouillons)).toEqual([]);
  });

  // Bug attrapé : l'état reçu est modifié en place (l'état React ne se rafraîchit pas).
  it("ne modifie pas l'état reçu", async () => {
    const { ecrireBrouillon } = await charger();
    const etat: EtatInterface = { ...PAR_DEFAUT, brouillons: {} };

    ecrireBrouillon(etat, "fil:a", "texte");

    expect(etat.brouillons).toEqual({});
  });

  // Bug attrapé : les retours à la ligne d'un brouillon multiligne sont perdus au stockage.
  it("garde un brouillon de plusieurs lignes à la réouverture", async () => {
    const { cleBrouillon, ecrireBrouillon, ecrireEtat, lireEtat, lireBrouillon } = await charger();
    const stockage = faux();
    const cle = cleBrouillon({ threadId: "fil-a", projet: "ventes" });

    ecrireEtat(stockage, ecrireBrouillon(PAR_DEFAUT, cle, "ligne un\nligne deux"));

    expect(lireBrouillon(lireEtat(stockage), cle)).toBe("ligne un\nligne deux");
  });
});
