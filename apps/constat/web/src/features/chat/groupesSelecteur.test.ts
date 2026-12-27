import { describe, expect, it } from "vitest";

// Spec 73 : le sélecteur de modèle range les modèles sous leur fournisseur, ne garde que les
// modèles actifs des fournisseurs connectés, et cherche par nom, `id` et nom du fournisseur.
// Les sélecteurs du projet (rubrique Modèles) et d'un agent (rubrique Agents) appellent la même
// fonction.
//
// Forme fixée par ces tests, module pur `features/chat/selecteurModele.ts` :
// - `groupesSelecteur(modeles, { sensible, recherche, retenu? })` reçoit la liste de
//   `lister_modeles` (chaque modèle porte `fournisseur: { id, nom }`, `disponible`, `raison`
//   éventuelle, `actif` (absent : actif) et `locale`) et rend
//   `[{ fournisseur: { id, nom }, locale, modeles: [{ id, nom, prix, grise, mention, retenu? }] }]` ;
// - les groupes suivent l'ordre de première apparition dans la liste : `lister_modeles` range les
//   modèles dans l'ordre des cartes de la rubrique Fournisseurs (test Python de la spec 73) ;
// - `locale` d'un groupe vient du champ `locale` de ses modèles (`fournisseur` n'a que id et nom) ;
// - recherche vide ou faite d'espaces : rien n'est filtré ; aucun résultat : `[]` (le composant
//   affiche alors « Aucun modèle ne correspond. ») ;
// - `retenu` (id du modèle retenu) : l'option de ce modèle a `retenu: true`, les autres non.
// Chargé à l'exécution : tant que la fonction manque, chaque test échoue, pas la compilation.

interface Fournisseur {
  id: string;
  nom: string;
}

interface ModeleListe {
  id: string;
  nom: string;
  statut: "courant" | "ancien";
  prix?: { entree: number; sortie: number } | null;
  cache: "explicite" | "automatique" | "aucun";
  capacites_inconnues: boolean;
  capacites?: { appel_outils?: boolean };
  actif?: boolean;
  locale: boolean;
  fournisseur: Fournisseur;
  disponible: boolean;
  raison?: string | null;
  permis?: boolean;
}

interface Option {
  id: string;
  nom: string;
  prix: string;
  grise: boolean;
  mention: string | null;
  retenu?: boolean;
}

interface Groupe {
  fournisseur: Fournisseur;
  locale: boolean;
  modeles: Option[];
}

interface OptionsGroupes {
  sensible: boolean;
  recherche: string;
  retenu?: string | null;
}

interface ModuleSelecteur {
  groupesSelecteur: (modeles: ModeleListe[], options: OptionsGroupes) => Groupe[];
}

const CHEMIN = "./selecteurModele";

async function groupes(modeles: ModeleListe[], options: Partial<OptionsGroupes> = {}) {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleSelecteur>;
  if (typeof module.groupesSelecteur !== "function") {
    throw new Error("groupesSelecteur absente de selecteurModele.ts");
  }
  return module.groupesSelecteur(modeles, { sensible: false, recherche: "", ...options });
}

/** Vue courte d'un résultat : `[[id du fournisseur, [ids des modèles]], ...]`. */
function forme(liste: Groupe[]): [string, string[]][] {
  return liste.map((g) => [g.fournisseur.id, g.modeles.map((m) => m.id)]);
}

const ANTHROPIC: Fournisseur = { id: "anthropic", nom: "Anthropic" };
const GEMINI: Fournisseur = { id: "gemini", nom: "Google Gemini" };
const OPENROUTER: Fournisseur = { id: "openrouter", nom: "OpenRouter" };
const OLLAMA: Fournisseur = { id: "ollama", nom: "Ollama" };

function modele(
  id: string,
  nom: string,
  fournisseur: Fournisseur,
  plus: Partial<ModeleListe> = {},
): ModeleListe {
  return {
    id,
    nom,
    statut: "courant",
    prix: { entree: 3, sortie: 15 },
    cache: "aucun",
    capacites_inconnues: false,
    capacites: { appel_outils: true },
    locale: false,
    fournisseur,
    disponible: true,
    ...plus,
  };
}

// L'exemple de la spec : Anthropic et Google connectés, OpenRouter refusé, Ollama local.
const OPUS = modele("anthropic:claude-opus-5-5", "Opus 5.5", ANTHROPIC);
const FABLE = modele("anthropic:claude-fable-5-2", "Fable 5.2", ANTHROPIC);
const GEMINI_PRO = modele("gemini:gemini-4-pro", "Gemini 4 Pro", GEMINI);
const REFUSE = modele("openrouter:mistral/large", "Mistral Large", OPENROUTER, {
  disponible: false,
  raison: "clé refusée",
});
const QWEN = modele("ollama:qwen3", "Qwen 3 (local)", OLLAMA, { locale: true, prix: null });

const EXEMPLE = [OPUS, FABLE, GEMINI_PRO, REFUSE];

describe("groupesSelecteur, contenu", () => {
  // Bug attrapé : un modèle d'un fournisseur refusé reste proposé (le front recalcule la
  // connexion au lieu de lire `disponible`, ou l'ignore) ; l'envoi recevrait MODELE_INDISPONIBLE.
  it("écarte les modèles indisponibles et groupe les autres sous leur fournisseur", async () => {
    const resultat = await groupes(EXEMPLE);

    expect(forme(resultat)).toEqual([
      ["anthropic", [OPUS.id, FABLE.id]],
      ["gemini", [GEMINI_PRO.id]],
    ]);
    expect(resultat.map((g) => g.fournisseur)).toEqual([ANTHROPIC, GEMINI]);
  });

  // Bug attrapé : seul `disponible` est lu : un modèle désactivé dans la rubrique Fournisseurs
  // (`actif: false`) que le serveur dirait encore disponible serait proposé.
  it("écarte un modèle désactivé", async () => {
    const desactive = { ...FABLE, actif: false };

    const resultat = await groupes([OPUS, desactive, GEMINI_PRO]);

    expect(forme(resultat)).toEqual([
      ["anthropic", [OPUS.id]],
      ["gemini", [GEMINI_PRO.id]],
    ]);
  });

  // Bug attrapé (relecture) : `CONSTAT_MODELES_PERMIS` fixe la liste, le serveur rend
  // `permis: false`, mais le menu propose quand même le modèle ; l'envoi serait refusé.
  it("écarte un modèle que le serveur ne permet pas", async () => {
    const resultat = await groupes([OPUS, { ...FABLE, permis: false }, GEMINI_PRO]);

    expect(forme(resultat)).toEqual([
      ["anthropic", [OPUS.id]],
      ["gemini", [GEMINI_PRO.id]],
    ]);
  });

  // Bug attrapé : les groupes sont créés à partir de la liste des fournisseurs, avant le
  // filtre : un fournisseur connecté sans modèle actif affiche un titre vide.
  it("ne donne pas de groupe à un fournisseur dont aucun modèle ne reste", async () => {
    const resultat = await groupes([OPUS, { ...GEMINI_PRO, actif: false }, REFUSE]);

    expect(forme(resultat)).toEqual([["anthropic", [OPUS.id]]]);
  });

  // Bug attrapé : un groupe par suite de modèles (Anthropic en deux groupes), ou des groupes
  // triés par nom au lieu de l'ordre de la rubrique Fournisseurs que suit la liste.
  it("garde un seul groupe par fournisseur, dans l'ordre de première apparition", async () => {
    const resultat = await groupes([GEMINI_PRO, OPUS, QWEN, FABLE]);

    expect(forme(resultat)).toEqual([
      ["gemini", [GEMINI_PRO.id]],
      ["anthropic", [OPUS.id, FABLE.id]],
      ["ollama", [QWEN.id]],
    ]);
  });

  // Bug attrapé : la mention « local » du titre lit le mauvais champ (toujours vraie, ou
  // toujours fausse).
  it("marque local le groupe d'un fournisseur local, et lui seul", async () => {
    const resultat = await groupes([OPUS, QWEN]);

    expect(resultat.map((g) => [g.fournisseur.id, g.locale])).toEqual([
      ["anthropic", false],
      ["ollama", true],
    ]);
  });

  // Bug attrapé : le modèle sans outils disparaît (la spec 33 le veut grisé, visible) au lieu
  // d'être gardé grisé.
  it("garde un modèle sans outils, grisé", async () => {
    const sansOutils = modele("gemini:gemini-4-lite", "Gemini 4 Lite", GEMINI, {
      capacites: { appel_outils: false },
    });

    const resultat = await groupes([GEMINI_PRO, sansOutils]);

    expect(resultat[0]?.modeles.map((o) => [o.id, o.grise])).toEqual([
      [GEMINI_PRO.id, false],
      [sansOutils.id, true],
    ]);
  });

  // Bug attrapé : la coche du modèle retenu n'est posée sur aucune ligne, ou sur toutes.
  it("marque l'option du modèle retenu, et elle seule", async () => {
    const resultat = await groupes(EXEMPLE, { retenu: FABLE.id });

    const marques = resultat.flatMap((g) => g.modeles).filter((o) => o.retenu === true);
    expect(marques.map((o) => o.id)).toEqual([FABLE.id]);
  });
});

describe("groupesSelecteur, recherche", () => {
  // Bug attrapé : la recherche est sensible à la casse (« gem » ne trouve pas « Gemini »).
  it("filtre par nom sans tenir compte de la casse", async () => {
    const resultat = await groupes(EXEMPLE, { recherche: "gem" });

    expect(forme(resultat)).toEqual([["gemini", [GEMINI_PRO.id]]]);
  });

  // Bug attrapé : les accents comptent, dans un sens ou dans l'autre (« modele » ne trouve pas
  // « Modèle », ou « opüs » ne trouve pas « Opus »).
  it("filtre sans tenir compte des accents, dans le nom comme dans la recherche", async () => {
    const accentue = modele("anthropic:essai", "Modèle d'essai", ANTHROPIC);

    expect(forme(await groupes([OPUS, accentue], { recherche: "MODELE" }))).toEqual([
      ["anthropic", [accentue.id]],
    ]);
    expect(forme(await groupes([OPUS, accentue], { recherche: "opüs" }))).toEqual([
      ["anthropic", [OPUS.id]],
    ]);
  });

  // Bug attrapé : la recherche ne lit que le nom : un `id` copié de la documentation du
  // fournisseur (« claude-fable ») ne trouve rien.
  it("filtre par id", async () => {
    const resultat = await groupes(EXEMPLE, { recherche: "claude-fable" });

    expect(forme(resultat)).toEqual([["anthropic", [FABLE.id]]]);
  });

  // Bug attrapé : chercher « google » ne trouve rien, les modèles Gemini n'ayant pas ce mot
  // dans leur nom ni leur id.
  it("filtre par nom de fournisseur et garde tout son groupe", async () => {
    const flash = modele("gemini:gemini-4-flash", "Gemini 4 Flash", GEMINI);

    const resultat = await groupes([OPUS, GEMINI_PRO, flash], { recherche: "Google" });

    expect(forme(resultat)).toEqual([["gemini", [GEMINI_PRO.id, flash.id]]]);
  });

  // Bug attrapé : un espace tapé par erreur vide la liste (la recherche n'est pas rognée).
  it("ne filtre rien pour une recherche faite d'espaces", async () => {
    const resultat = await groupes(EXEMPLE, { recherche: "   " });

    expect(forme(resultat)).toEqual(forme(await groupes(EXEMPLE)));
  });

  // Bug attrapé : la recherche ramène un modèle indisponible que le filtre avait écarté (filtre
  // appliqué après la recherche sur la liste brute).
  it("ne ramène pas un modèle indisponible qui correspond", async () => {
    const resultat = await groupes(EXEMPLE, { recherche: "mistral" });

    expect(resultat).toEqual([]);
  });

  // Bug attrapé : sans résultat, des groupes vides restent (titres seuls) au lieu d'une liste
  // vide, et le composant ne peut pas afficher « Aucun modèle ne correspond. ».
  it("rend une liste vide quand rien ne correspond", async () => {
    const resultat = await groupes(EXEMPLE, { recherche: "zzz-introuvable" });

    expect(resultat).toEqual([]);
  });
});

describe("groupesSelecteur, projet sensible", () => {
  // Bug attrapé : en projet sensible, un modèle distant reste proposé (les données quittent le
  // poste) ; ou le filtre local s'applique aussi hors projet sensible.
  it("ne garde que les groupes des fournisseurs locaux", async () => {
    const liste = [...EXEMPLE, QWEN];

    expect(forme(await groupes(liste, { sensible: true }))).toEqual([["ollama", [QWEN.id]]]);
    expect(forme(await groupes(liste, { sensible: false })).map(([id]) => id)).toEqual([
      "anthropic",
      "gemini",
      "ollama",
    ]);
  });

  // Bug attrapé : en projet sensible sans fournisseur local, un groupe distant est rendu au lieu
  // d'une liste vide (le composant n'afficherait pas l'avertissement de la spec 34).
  it("rend une liste vide sans aucun fournisseur local", async () => {
    expect(await groupes(EXEMPLE, { sensible: true })).toEqual([]);
  });
});

describe("sélecteurs du projet et d'un agent", () => {
  // Bug attrapé : les sélecteurs des rubriques Modèles et Agents gardent leur propre filtre
  // (`modelesPourSelecteur`, liste plate du manifeste) et proposent un modèle d'un fournisseur
  // refusé ou désactivé, que le serveur refuserait ensuite.
  it("ne listent que les modèles des fournisseurs connectés, groupés par fournisseur", async () => {
    const deepseek = { id: "deepseek", nom: "DeepSeek" };
    const sansCle = { disponible: false, raison: "clé absente" };
    const catalogue = [
      OPUS,
      REFUSE,
      GEMINI_PRO,
      modele("deepseek:deepseek-chat", "DeepSeek Chat", deepseek, sansCle),
      FABLE,
    ];

    const resultat = await groupes(catalogue);

    expect(forme(resultat)).toEqual([
      ["anthropic", [OPUS.id, FABLE.id]],
      ["gemini", [GEMINI_PRO.id]],
    ]);
  });
});
