import { describe, expect, it } from "vitest";

// Spec 33, interface (conversation) : près de la saisie, le sélecteur de modèle montre le nom, le
// prix d'entrée et de sortie, grise « n'appelle pas d'outils » et dit d'où vient le choix.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/selecteurModele.ts` :
// - `origineModele({ agent, fil, projet, defaut })` : `{ modele, origine }`, du plus fort au plus
//   faible agent de l'utilisateur, fil, projet, défaut (même règle que l'agent, `modeles.retenu`) ;
//   un niveau vide (`null`, `undefined` ou chaîne vide) est sauté ; `origine` vaut `agent`, `fil`,
//   `projet` ou `defaut` ;
// - `libelleOrigine(origine)` : le texte affiché, un texte distinct par origine ;
// - spec 73 : `groupesSelecteur(modeles, { sensible, recherche })` remplace la liste plate
//   d'`optionsSelecteur` ; ses options, `{ id, nom, prix, grise, mention }`, rangées par
//   fournisseur ; `grise` est vrai pour un modèle dont `capacites.appel_outils` est faux, avec la
//   mention « n'appelle pas d'outils » ; un modèle aux capacités inconnues n'est pas grisé et porte
//   la mention « capacités inconnues » ; `prix` est le prix compact « 3 / 15 $ » (entrée / sortie
//   par million de tokens), ou une chaîne vide sans prix (spec 73 : « rien si inconnu »).
//   Les autres comportements de `groupesSelecteur` sont dans `groupesSelecteur.test.ts`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Origine = "agent" | "fil" | "projet" | "defaut";

interface ModeleListe {
  id: string;
  nom: string;
  statut: "courant" | "ancien";
  prix?: { entree: number; sortie: number; cache_lu?: number };
  cache: "explicite" | "automatique" | "aucun";
  capacites_inconnues: boolean;
  capacites?: { appel_outils?: boolean };
  fournisseur: { id: string; nom: string };
  disponible: boolean;
}

interface Option {
  id: string;
  nom: string;
  prix: string;
  grise: boolean;
  mention: string | null;
}

interface Groupe {
  fournisseur: { id: string; nom: string };
  locale: boolean;
  modeles: Option[];
}

interface ModuleSelecteur {
  origineModele: (niveaux: {
    agent?: string | null;
    fil?: string | null;
    projet?: string | null;
    defaut: string;
  }) => { modele: string; origine: Origine };
  libelleOrigine: (origine: Origine) => string;
  groupesSelecteur: (
    modeles: ModeleListe[],
    options: { sensible: boolean; recherche: string },
  ) => Groupe[];
}

const CHEMIN = "./selecteurModele";

async function charger(): Promise<ModuleSelecteur> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleSelecteur>;
  return module as ModuleSelecteur;
}

/** Les espaces insécables d'`Intl` se comparent comme des espaces. */
function normaliser(texte: string): string {
  return texte.replace(/\s/g, " ");
}

const OPENROUTER = { id: "openrouter", nom: "OpenRouter" };

const MODELES: ModeleListe[] = [
  {
    id: "openrouter:essai/avec-outils",
    nom: "Modèle avec outils",
    statut: "courant",
    prix: { entree: 3, sortie: 15 },
    cache: "explicite",
    capacites_inconnues: false,
    capacites: { appel_outils: true },
    fournisseur: OPENROUTER,
    disponible: true,
  },
  {
    id: "openrouter:essai/sans-outils",
    nom: "Modèle sans outils",
    statut: "courant",
    prix: { entree: 0.3, sortie: 1.5 },
    cache: "aucun",
    capacites_inconnues: false,
    capacites: { appel_outils: false },
    fournisseur: OPENROUTER,
    disponible: true,
  },
  {
    id: "openrouter:essai/inconnu",
    nom: "Modèle sans profil",
    statut: "courant",
    cache: "aucun",
    capacites_inconnues: true,
    fournisseur: OPENROUTER,
    disponible: true,
  },
];

/** Toutes les options des groupes, dans l'ordre affiché. */
async function optionsAPlat(): Promise<Option[]> {
  const { groupesSelecteur } = await charger();
  return groupesSelecteur(MODELES, { sensible: false, recherche: "" }).flatMap((g) => g.modeles);
}

describe("origineModele", () => {
  // Bug attrapé : l'ordre est faux (le projet l'emporte sur le fil) et l'interface affiche un
  // modèle que l'agent n'utilisera pas.
  it("choisit agent, puis fil, puis projet, puis défaut, et rend l'origine", async () => {
    const { origineModele } = await charger();
    const tous = { agent: "a", fil: "f", projet: "p", defaut: "d" };

    expect(origineModele(tous)).toEqual({ modele: "a", origine: "agent" });
    expect(origineModele({ ...tous, agent: null })).toEqual({ modele: "f", origine: "fil" });
    expect(origineModele({ ...tous, agent: null, fil: null })).toEqual({
      modele: "p",
      origine: "projet",
    });
    expect(origineModele({ defaut: "d" })).toEqual({ modele: "d", origine: "defaut" });
  });

  // Bug attrapé : une chaîne vide (modèle effacé) est prise pour un choix et masque le niveau
  // suivant.
  it("saute un niveau vide, chaîne vide comprise", async () => {
    const { origineModele } = await charger();

    expect(origineModele({ agent: "", fil: undefined, projet: "p", defaut: "d" })).toEqual({
      modele: "p",
      origine: "projet",
    });
  });
});

describe("libelleOrigine", () => {
  // Bug attrapé : deux origines affichent le même texte, l'utilisateur ne sait pas d'où vient le
  // modèle ni où le changer.
  it("rend un texte distinct et non vide pour chaque origine", async () => {
    const { libelleOrigine } = await charger();
    const origines: Origine[] = ["agent", "fil", "projet", "defaut"];

    const textes = origines.map((o) => libelleOrigine(o));

    expect(textes.every((t) => t.trim() !== "")).toBe(true);
    expect(new Set(textes).size).toBe(origines.length);
    expect(libelleOrigine("agent")).toContain("agent");
    expect(libelleOrigine("fil")).toContain("fil");
    expect(libelleOrigine("projet")).toContain("projet");
  });
});

// Spec 73 : ces tests passaient par la liste plate d'`optionsSelecteur` ; ils passent par les
// options des groupes de `groupesSelecteur`. Le test du prix suit le format compact de la spec 73.
describe("options de groupesSelecteur", () => {
  // Bug attrapé : un modèle qui n'appelle pas d'outils reste choisissable sans avertissement : la
  // conversation ne pourrait plus interroger les données.
  it("grise un modèle qui n'appelle pas d'outils et le dit", async () => {
    const options = await optionsAPlat();

    const sans = options.find((o) => o.id === "openrouter:essai/sans-outils");
    expect(sans?.grise).toBe(true);
    expect(sans?.mention).toBe("n'appelle pas d'outils");
  });

  // Bug attrapé : la garde grise tout, ou grise un modèle dont on ignore les capacités (modèle
  // ajouté par l'utilisateur, accepté par l'agent).
  it("ne grise ni un modèle à outils ni un modèle aux capacités inconnues, qu'il marque", async () => {
    const options = await optionsAPlat();

    const avec = options.find((o) => o.id === "openrouter:essai/avec-outils");
    const inconnu = options.find((o) => o.id === "openrouter:essai/inconnu");
    expect(avec?.grise).toBe(false);
    expect(avec?.mention).toBeNull();
    expect(inconnu?.grise).toBe(false);
    expect(inconnu?.mention).toBe("capacités inconnues");
  });

  // Bug attrapé : le prix de sortie manque, est donné par token au lieu de par million, garde
  // l'ancien libellé long, ou un modèle sans prix affiche « 0 $ » (gratuit) au lieu de rien.
  it("donne le prix compact « entrée / sortie $ », ou rien sans prix", async () => {
    const options = await optionsAPlat();

    const [avec, sans, inconnu] = options.map((o) => normaliser(o.prix));
    expect(avec).toBe("3 / 15 $");
    expect(sans).toBe("0,3 / 1,5 $");
    expect(inconnu).toBe("");
  });

  // Bug attrapé : les modèles d'un fournisseur sont réordonnés ou filtrés, le sélecteur ne suit
  // plus la rubrique Modèles.
  it("garde l'ordre et le nom de la liste du manifeste dans le groupe", async () => {
    const options = await optionsAPlat();

    expect(options.map((o) => [o.id, o.nom])).toEqual(MODELES.map((m) => [m.id, m.nom]));
  });
});
