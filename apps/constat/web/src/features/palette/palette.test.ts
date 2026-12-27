import { describe, expect, it, vi } from "vitest";

// Spec 43, « Palette » : recherche, classement, palette vide, groupage, plafond de 50 résultats,
// navigation clavier (flèches, Entrée, Échap avec retour du focus), en logique pure.
//
// Forme fixée par ces tests (module pur `features/palette/palette.ts`) :
// - `MAX_RESULTATS` : 50 ;
// - `EntreePalette` : `{ id, libelle, groupe, categorie, motsCles, raccourci?, lancer }` où
//   `categorie` vaut `"commande" | "projet-ouvert" | "autre-projet"` ;
// - `rechercherPalette(entrees, requete, recents = [])` :
//   - requête vide ou d'espaces : jusqu'à 10 objets récents (dans l'ordre de `recents`, objets
//     absents ignorés), suivis des commandes disponibles, plafonné à 50 ;
//   - requête non vide : filtre sans casse ni accent sur `libelle` et `motsCles`, classe en quatre
//     rangs (début du libellé > début d'un mot du libellé > contenu du libellé > mot-clé), puis
//     départage par récence (indice dans `recents`), puis ordre alphabétique ; plafonné à 50 ;
// - `grouperPalette(resultats, options)` avec `options = { vide, recents? }` : regroupe sans
//   section vide : en mode vide (« Récents », puis « Commandes ») ; en recherche (« Commandes »,
//   puis « Projet ouvert », puis « Autres projets ») ;
// - `creerControleurPalette()` : `{ etat(), ouvrir(focusAvant), saisir(requete),
//   deplacer(delta, total), valider(resultats), fermer() }`. Entrée (`valider`) lance l'option
//   active et ferme sans rendre le focus à l'élément d'avant ; Échap (`fermer`) ferme et appelle
//   `focusAvant.focus()` une fois.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type CategoriePalette = "commande" | "projet-ouvert" | "autre-projet";

interface EntreePalette {
  id: string;
  libelle: string;
  groupe: string;
  categorie: CategoriePalette;
  motsCles: readonly string[];
  raccourci?: string | null;
  lancer: () => void;
}

interface GroupePalette {
  titre: string;
  entrees: EntreePalette[];
}

interface Focusable {
  focus: () => void;
}

interface EtatPalette {
  ouverte: boolean;
  requete: string;
  indexActif: number;
}

interface ControleurPalette {
  etat: () => EtatPalette;
  ouvrir: (focusAvant: Focusable | null) => void;
  saisir: (requete: string) => void;
  deplacer: (delta: 1 | -1, total: number) => void;
  valider: (resultats: readonly EntreePalette[]) => boolean;
  fermer: () => void;
}

interface ModulePalette {
  MAX_RESULTATS: number;
  rechercherPalette: (
    entrees: readonly EntreePalette[],
    requete: string,
    recents?: readonly string[],
  ) => EntreePalette[];
  grouperPalette: (
    resultats: readonly EntreePalette[],
    options: { vide: boolean; recents?: readonly string[] },
  ) => GroupePalette[];
  creerControleurPalette: () => ControleurPalette;
}

const CHEMIN = "./palette";

async function charger(): Promise<ModulePalette> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModulePalette;
}

function entree(
  id: string,
  libelle: string,
  surcharge: Partial<Omit<EntreePalette, "id" | "libelle">> = {},
): EntreePalette {
  return {
    id,
    libelle,
    groupe: surcharge.categorie === "commande" ? "Navigation" : "Support",
    categorie: "projet-ouvert",
    motsCles: [],
    raccourci: null,
    lancer: vi.fn(),
    ...surcharge,
  };
}

describe("rechercherPalette : normalisation et classement", () => {
  // Bug attrapé : recherche sensible à la casse ou aux accents (« cles » rate « Clés »,
  // « etapes » rate « Étapes », « FIABILITE » rate « Fiabilité »).
  it("cherche sans casse ni accent dans le libellé et les mots-clés", async () => {
    const { rechercherPalette } = await charger();
    const entrees = [
      entree("rubrique:cles", "Clés", { motsCles: ["api", "secrets"] }),
      entree("cmd:etapes", "Résumer les étapes", { categorie: "commande" }),
      entree("obj:fiabilite", "Fiabilité des ventes"),
      entree("obj:sans-rapport", "Stocks entrepôt"),
    ];

    expect(rechercherPalette(entrees, "cles").map((e) => e.id)).toEqual(["rubrique:cles"]);
    expect(rechercherPalette(entrees, "CLÉS").map((e) => e.id)).toEqual(["rubrique:cles"]);
    expect(rechercherPalette(entrees, "ETAPES").map((e) => e.id)).toEqual(["cmd:etapes"]);
    expect(rechercherPalette(entrees, "fiabilite").map((e) => e.id)).toEqual(["obj:fiabilite"]);
    expect(rechercherPalette(entrees, "secrets").map((e) => e.id)).toEqual(["rubrique:cles"]);
  });

  // Bug attrapé : pas de classement par pertinence : « bil » laisse « Fiabilité » devant
  // « Bilan mensuel » (critère exact de la spec 43).
  it("classe « bil » avec « Bilan mensuel » avant « Fiabilité »", async () => {
    const { rechercherPalette } = await charger();
    const entrees = [entree("obj:fiabilite", "Fiabilité"), entree("obj:bilan", "Bilan mensuel")];

    const resultats = rechercherPalette(entrees, "bil");

    expect(resultats.map((e) => e.libelle)).toEqual(["Bilan mensuel", "Fiabilité"]);
  });

  // Bug attrapé : un des quatre rangs de classement est confondu (début du libellé, début d'un
  // mot du libellé, sous-chaîne du libellé, mot-clé).
  it("respecte les quatre rangs : début du libellé > début de mot > contenu > mot-clé", async () => {
    const { rechercherPalette } = await charger();
    const entrees = [
      entree("r4", "Paramètres", { motsCles: ["bilan"] }),
      entree("r3", "Fiabilité"),
      entree("r2", "Suivi bilatéral"),
      entree("r1", "Bilan mensuel"),
    ];

    const resultats = rechercherPalette(entrees, "bil");

    expect(resultats.map((e) => e.id)).toEqual(["r1", "r2", "r3", "r4"]);
  });

  // Bug attrapé : à rang égal, l'ordre alphabétique ou l'ordre d'insertion passe avant les objets
  // ouverts récemment.
  it("fait passer un objet récent devant à rang égal, puis trie par ordre alphabétique", async () => {
    const { rechercherPalette } = await charger();
    const entrees = [
      entree("support:bilan-annuel", "Bilan annuel"),
      entree("support:bilan-mensuel", "Bilan mensuel"),
      entree("projet:bilan-2026", "Bilan 2026", { categorie: "autre-projet" }),
      entree("support:bilan-hebdo", "Bilan hebdomadaire"),
    ];
    // « Bilan mensuel » a été ouvert le plus récemment, puis « Bilan hebdomadaire ».
    const recents = ["support:bilan-mensuel", "support:bilan-hebdo"];

    const resultats = rechercherPalette(entrees, "bilan", recents);

    expect(resultats.map((e) => e.id)).toEqual([
      "support:bilan-mensuel",
      "support:bilan-hebdo",
      "projet:bilan-2026",
      "support:bilan-annuel",
    ]);
  });

  // Bug attrapé : un objet récent qui ne correspond que par mot-clé passe devant un résultat qui
  // commence par la recherche (la récence ne doit départager qu'à rang égal).
  it("ne laisse pas la récence renverser un rang meilleur", async () => {
    const { rechercherPalette } = await charger();
    const entrees = [entree("obj:fiabilite", "Fiabilité"), entree("obj:bilan", "Bilan mensuel")];

    const resultats = rechercherPalette(entrees, "bil", ["obj:fiabilite"]);

    expect(resultats.map((e) => e.id)).toEqual(["obj:bilan", "obj:fiabilite"]);
  });

  // Bug attrapé : une recherche qui ne correspond à rien renvoie toute la liste.
  it("rend une liste vide quand rien ne correspond", async () => {
    const { rechercherPalette } = await charger();
    const entrees = [entree("obj:bilan", "Bilan mensuel")];

    expect(rechercherPalette(entrees, "zzzz-introuvable")).toEqual([]);
  });

  // Bug attrapé : plus de 50 résultats rendus (ralentit la palette sur un gros projet).
  it("plafonne les résultats à MAX_RESULTATS (50)", async () => {
    const { MAX_RESULTATS, rechercherPalette } = await charger();
    expect(MAX_RESULTATS).toBe(50);
    const entrees = Array.from({ length: 80 }, (_, i) =>
      entree(`analyse:a-${String(i).padStart(2, "0")}`, `Analyse ventes ${i}`),
    );

    const resultats = rechercherPalette(entrees, "analyse");

    expect(resultats).toHaveLength(50);
  });
});

describe("rechercherPalette : palette vide (récents puis commandes)", () => {
  // Bug attrapé : à l'ouverture sans recherche, les commandes passent avant les objets récents,
  // ou les objets non récents noient la liste.
  it("liste les objets récents d'abord, puis les commandes disponibles", async () => {
    const { rechercherPalette } = await charger();
    const entrees = [
      entree("cmd:nouvelle", "Nouvelle conversation", { categorie: "commande" }),
      entree("cmd:parametres", "Paramètres", { categorie: "commande" }),
      entree("support:bilan", "Bilan mensuel", { categorie: "projet-ouvert" }),
      entree("projet:ventes", "Ventes 2026", { categorie: "autre-projet" }),
      entree("analyse:autre", "Analyse jamais ouverte", { categorie: "projet-ouvert" }),
    ];

    const resultats = rechercherPalette(entrees, "", ["projet:ventes", "support:bilan"]);

    expect(resultats.map((e) => e.id)).toEqual([
      "projet:ventes",
      "support:bilan",
      "cmd:nouvelle",
      "cmd:parametres",
    ]);
    // Un objet non récent n'encombre pas la palette vide.
    expect(resultats.map((e) => e.id)).not.toContain("analyse:autre");
  });

  // Bug attrapé : des espaces seuls dans le champ déclenchent une recherche vide qui n'affiche rien.
  it("traite une recherche faite d'espaces comme une palette vide", async () => {
    const { rechercherPalette } = await charger();
    const entrees = [
      entree("cmd:nouvelle", "Nouvelle conversation", { categorie: "commande" }),
      entree("support:bilan", "Bilan mensuel"),
    ];

    expect(rechercherPalette(entrees, "   ", ["support:bilan"]).map((e) => e.id)).toEqual([
      "support:bilan",
      "cmd:nouvelle",
    ]);
  });

  // Bug attrapé : un objet récent supprimé depuis fait planter l'ouverture ou laisse un trou, ou
  // plus de dix récents sont affichés.
  it("ignore les ids récents absents et garde au plus dix objets récents", async () => {
    const { rechercherPalette } = await charger();
    const objets = Array.from({ length: 12 }, (_, i) => entree(`obj:${i}`, `Objet ${i}`));
    const cmd = entree("cmd:parametres", "Paramètres", { categorie: "commande" });
    const recents = ["obj:supprime", ...objets.map((o) => o.id)];

    const resultats = rechercherPalette([cmd, ...objets], "", recents);

    expect(resultats.slice(0, 10).map((e) => e.id)).toEqual(objets.slice(0, 10).map((o) => o.id));
    expect(resultats[10]?.id).toBe("cmd:parametres");
    expect(resultats).toHaveLength(11);
  });
});

describe("grouperPalette : ordre des sections", () => {
  // Bug attrapé : en recherche, les autres projets passent avant les commandes ou le projet ouvert,
  // ou une section vide reste affichée.
  it("groupe en recherche : Commandes, Projet ouvert, Autres projets, sans groupe vide", async () => {
    const { grouperPalette } = await charger();
    const resultats = [
      entree("autre:p2", "Bilan 2025", { categorie: "autre-projet" }),
      entree("obj:s1", "Bilan mensuel", { categorie: "projet-ouvert" }),
      entree("cmd:c1", "Nouveau bilan", { categorie: "commande" }),
    ];

    const groupes = grouperPalette(resultats, { vide: false });

    expect(groupes.map((g) => g.titre)).toEqual(["Commandes", "Projet ouvert", "Autres projets"]);
    expect(groupes[0]?.entrees.map((e) => e.id)).toEqual(["cmd:c1"]);
    expect(groupes[1]?.entrees.map((e) => e.id)).toEqual(["obj:s1"]);
    expect(groupes[2]?.entrees.map((e) => e.id)).toEqual(["autre:p2"]);

    // Sans autre projet : la troisième section n'apparaît pas.
    const sansAutre = grouperPalette(resultats.slice(1), { vide: false });
    expect(sansAutre.map((g) => g.titre)).toEqual(["Commandes", "Projet ouvert"]);
  });

  // Bug attrapé : palette vide, la section « Récents » apparaît après « Commandes » ou s'affiche
  // vide au premier lancement.
  it("groupe en palette vide : Récents puis Commandes, et omet Récents s'il est vide", async () => {
    const { grouperPalette } = await charger();
    const rec = entree("support:bilan", "Bilan mensuel", { categorie: "projet-ouvert" });
    const cmd = entree("cmd:nouvelle", "Nouvelle conversation", { categorie: "commande" });

    const avecRecents = grouperPalette([rec, cmd], { vide: true, recents: ["support:bilan"] });
    expect(avecRecents.map((g) => g.titre)).toEqual(["Récents", "Commandes"]);

    const sansRecents = grouperPalette([cmd], { vide: true, recents: [] });
    expect(sansRecents.map((g) => g.titre)).toEqual(["Commandes"]);
  });
});

describe("creerControleurPalette : flèches, Entrée, Échap et retour du focus", () => {
  // Bug attrapé : Entrée ne lance pas l'option active (ou lance toujours la première), ou laisse
  // la palette ouverte après exécution.
  it("Entrée lance la commande choisie aux flèches et ferme la palette", async () => {
    const { creerControleurPalette } = await charger();
    const controleur = creerControleurPalette();
    const focusAvant = { focus: vi.fn() };
    const lancer1 = vi.fn();
    const lancer2 = vi.fn();
    const resultats = [
      entree("a", "Première", { lancer: lancer1 }),
      entree("b", "Seconde", { lancer: lancer2 }),
    ];

    controleur.ouvrir(focusAvant);
    controleur.deplacer(1, resultats.length);
    const lancee = controleur.valider(resultats);

    expect(lancee).toBe(true);
    expect(lancer1).not.toHaveBeenCalled();
    expect(lancer2).toHaveBeenCalledTimes(1);
    expect(controleur.etat().ouverte).toBe(false);
    // Après exécution d'une commande, la commande gère le focus (on ne le vole pas vers l'ancien).
    expect(focusAvant.focus).not.toHaveBeenCalled();
  });

  // Bug attrapé : Échap ferme la palette mais laisse le focus perdu sur `document.body`, ou
  // rappelle `focus()` deux fois.
  it("Échap ferme la palette et rend le focus à l'élément d'avant une seule fois", async () => {
    const { creerControleurPalette } = await charger();
    const controleur = creerControleurPalette();
    const focusAvant = { focus: vi.fn() };

    controleur.ouvrir(focusAvant);
    expect(controleur.etat().ouverte).toBe(true);

    controleur.fermer();
    controleur.fermer();

    expect(controleur.etat().ouverte).toBe(false);
    expect(focusAvant.focus).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : presser ⌘K alors que la palette est déjà ouverte écrase l'élément d'avant par
  // le champ de la palette elle-même, et Échap ne rend plus le vrai focus.
  it("ne perd pas l'élément d'avant si ouvrir est rappelé alors que la palette est déjà ouverte", async () => {
    const { creerControleurPalette } = await charger();
    const controleur = creerControleurPalette();
    const saisie = { focus: vi.fn() };
    const champPalette = { focus: vi.fn() };

    controleur.ouvrir(saisie);
    controleur.ouvrir(champPalette);
    controleur.fermer();

    expect(saisie.focus).toHaveBeenCalledTimes(1);
    expect(champPalette.focus).not.toHaveBeenCalled();
  });

  // Bug attrapé : Entrée sur une liste vide lève une exception, ou les flèches sortent des bornes,
  // ou taper une nouvelle recherche garde un index actif hors de la nouvelle liste.
  it("gère la navigation circulaire, la remise à zéro à la saisie et une liste vide", async () => {
    const { creerControleurPalette } = await charger();
    const controleur = creerControleurPalette();
    controleur.ouvrir(null);

    // Flèche haut depuis 0 boucle vers la dernière option.
    controleur.deplacer(-1, 3);
    expect(controleur.etat().indexActif).toBe(2);
    controleur.deplacer(1, 3);
    expect(controleur.etat().indexActif).toBe(0);

    // Saisir remet l'index actif à 0.
    controleur.deplacer(1, 3);
    controleur.saisir("bilan");
    expect(controleur.etat()).toEqual({ ouverte: true, requete: "bilan", indexActif: 0 });

    // Valider sans résultat ne ferme pas et ne lève pas.
    expect(controleur.valider([])).toBe(false);
    expect(controleur.etat().ouverte).toBe(true);
    controleur.deplacer(1, 0);
    expect(controleur.etat().indexActif).toBe(0);
  });
});
