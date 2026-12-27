import { describe, expect, it, vi } from "vitest";

// Spec 48 : garde des brouillons dans les Paramètres.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur
// `features/parametres/gardeBrouillons.ts` :
// - `RUBRIQUES_GARDEES` : les 8 rubriques citées par la spec (`donnees`, `glossaire`, `metriques`,
//   `contexte-metier`, `connaissances`, `skills`, `agents`, `memoire`) ;
// - `creerGardeBrouillons()` : contrôleur pur d'état des brouillons :
//   * `declarerBrouillon(rubrique, { modifie, enregistrer, abandonner? })` : met à jour l'état
//     non enregistré d'une rubrique et ses actions d'enregistrement / d'abandon ;
//   * `aPointDansLeRail(rubrique)` : vrai si la rubrique porte une saisie non enregistrée ;
//   * `aSaisieNonEnregistree()` : vrai si au moins une rubrique porte une saisie non enregistrée ;
//   * `demanderSortie(rubriqueCourante, action, executer)` : si un brouillon empêche la sortie
//     (brouillon sur `rubriqueCourante` pour un changement de rubrique, ou n'importe quel brouillon
//     pour fermer la fenêtre ou changer de projet), ouvre la boîte sans appeler `executer` et rend
//     `false` ; sinon appelle `executer` tout de suite et rend `true` ;
//   * `boiteOuverte()` : `{ rubrique, action }` quand la boîte est ouverte, sinon `null` ;
//   * `annuler()` : ferme la boîte, garde la saisie et le point, n'appelle pas `executer` ;
//   * `abandonner()` : appelle `abandonner()` du brouillon, efface le point, ferme la boîte et
//     appelle `executer()` ;
//   * `enregistrer()` : appelle `enregistrer()` du brouillon ; s'il réussit (`true`), efface le
//     point, ferme la boîte et appelle `executer()` ; s'il échoue (`false` ou promesse rejetée),
//     reste sur la rubrique (`executer` non appelé) et garde le point ;
// - `gererFermetureNavigateur(aBrouillon, evenement)` : appelle `evenement.preventDefault()` et
//   pose `evenement.returnValue = ""` seulement quand `aBrouillon` est vrai.
//
// Chargé par import dynamique sur chemin variable : tant que le module manque, chaque test échoue
// à l'exécution sans casser `tsc`.

type ActionSortie =
  { type: "rubrique"; cible: string } | { type: "fermer" } | { type: "projet"; cible: string };

interface DeclarationBrouillon {
  modifie: boolean;
  enregistrer: () => Promise<boolean>;
  abandonner?: () => void;
}

interface BoiteBrouillon {
  rubrique: string;
  action: ActionSortie;
}

interface GardeBrouillons {
  declarerBrouillon: (rubrique: string, declaration: DeclarationBrouillon) => void;
  aPointDansLeRail: (rubrique: string) => boolean;
  aSaisieNonEnregistree: () => boolean;
  demanderSortie: (rubriqueCourante: string, action: ActionSortie, executer: () => void) => boolean;
  boiteOuverte: () => BoiteBrouillon | null;
  annuler: () => void;
  abandonner: () => void;
  enregistrer: () => Promise<boolean>;
}

interface EvenementFermeture {
  preventDefault: () => void;
  returnValue: string;
}

interface ModuleGardeBrouillons {
  RUBRIQUES_GARDEES: readonly string[];
  creerGardeBrouillons: () => GardeBrouillons;
  gererFermetureNavigateur: (aBrouillon: boolean, evenement: EvenementFermeture) => boolean;
}

const CHEMIN = "./gardeBrouillons";

async function charger(): Promise<ModuleGardeBrouillons> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleGardeBrouillons;
}

const ATTENDUES = [
  "donnees",
  "glossaire",
  "metriques",
  "contexte-metier",
  "connaissances",
  "skills",
  "agents",
  "memoire",
  "general", // Spec 62 : la rubrique Général devient un formulaire gardé.
];

describe("RUBRIQUES_GARDEES", () => {
  // Bug attrapé : une des huit rubriques éditables de la spec (par exemple Mémoire ou
  // Connaissances) n'est pas gardée.
  it("couvre exactement les rubriques gardées (huit de la spec 48, Général de la spec 62)", async () => {
    const { RUBRIQUES_GARDEES } = await charger();

    expect([...RUBRIQUES_GARDEES].sort()).toEqual([...ATTENDUES].sort());
  });
});

describe("garde des brouillons", () => {
  // Bug attrapé : le point n'apparaît pas dans le rail pour la rubrique modifiée, ou apparaît
  // aussi sur les autres rubriques.
  it("pose un point dans le rail sur la seule rubrique qui porte une saisie non enregistrée", async () => {
    const { creerGardeBrouillons } = await charger();
    const garde = creerGardeBrouillons();

    expect(garde.aPointDansLeRail("donnees")).toBe(false);
    expect(garde.aSaisieNonEnregistree()).toBe(false);

    garde.declarerBrouillon("donnees", {
      modifie: true,
      enregistrer: () => Promise.resolve(true),
    });

    expect(garde.aPointDansLeRail("donnees")).toBe(true);
    expect(garde.aPointDansLeRail("glossaire")).toBe(false);
    expect(garde.aSaisieNonEnregistree()).toBe(true);
  });

  // Bug attrapé : la boîte s'ouvre même sans saisie non enregistrée.
  it("change de rubrique tout de suite sans ouvrir la boîte quand rien n'est modifié", async () => {
    const { creerGardeBrouillons } = await charger();
    const garde = creerGardeBrouillons();
    const allerGlossaire = vi.fn();

    const passe = garde.demanderSortie(
      "donnees",
      { type: "rubrique", cible: "glossaire" },
      allerGlossaire,
    );

    expect(passe).toBe(true);
    expect(garde.boiteOuverte()).toBeNull();
    expect(allerGlossaire).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : changer de rubrique jette silencieusement le brouillon au lieu d'ouvrir la boîte.
  it("ouvrir une autre rubrique avec une saisie non enregistrée ouvre la boîte sans changer encore", async () => {
    const { creerGardeBrouillons } = await charger();
    const garde = creerGardeBrouillons();
    const allerGlossaire = vi.fn();
    garde.declarerBrouillon("donnees", {
      modifie: true,
      enregistrer: () => Promise.resolve(true),
    });

    const passe = garde.demanderSortie(
      "donnees",
      { type: "rubrique", cible: "glossaire" },
      allerGlossaire,
    );

    expect(passe).toBe(false);
    expect(allerGlossaire).not.toHaveBeenCalled();
    expect(garde.boiteOuverte()).toEqual({
      rubrique: "donnees",
      action: { type: "rubrique", cible: "glossaire" },
    });
  });

  // Bug attrapé : « Annuler » change quand même de rubrique ou efface la saisie.
  it("« Annuler » ferme la boîte, garde la saisie et le point, et reste sur la rubrique", async () => {
    const { creerGardeBrouillons } = await charger();
    const garde = creerGardeBrouillons();
    const enregistrer = vi.fn(() => Promise.resolve(true));
    const abandonner = vi.fn();
    const allerGlossaire = vi.fn();
    garde.declarerBrouillon("donnees", { modifie: true, enregistrer, abandonner });
    garde.demanderSortie("donnees", { type: "rubrique", cible: "glossaire" }, allerGlossaire);

    garde.annuler();

    expect(garde.boiteOuverte()).toBeNull();
    expect(garde.aPointDansLeRail("donnees")).toBe(true);
    expect(enregistrer).not.toHaveBeenCalled();
    expect(abandonner).not.toHaveBeenCalled();
    expect(allerGlossaire).not.toHaveBeenCalled();
  });

  // Bug attrapé : « Abandonner » laisse le point dans le rail, n'appelle pas la remise à zéro ou
  // n'exécute pas le changement demandé.
  it("« Abandonner » jette la saisie, retire le point puis change de rubrique", async () => {
    const { creerGardeBrouillons } = await charger();
    const garde = creerGardeBrouillons();
    const enregistrer = vi.fn(() => Promise.resolve(true));
    const abandonner = vi.fn();
    const allerGlossaire = vi.fn();
    garde.declarerBrouillon("donnees", { modifie: true, enregistrer, abandonner });
    garde.demanderSortie("donnees", { type: "rubrique", cible: "glossaire" }, allerGlossaire);

    garde.abandonner();

    expect(abandonner).toHaveBeenCalledTimes(1);
    expect(enregistrer).not.toHaveBeenCalled();
    expect(garde.aPointDansLeRail("donnees")).toBe(false);
    expect(garde.boiteOuverte()).toBeNull();
    expect(allerGlossaire).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : « Enregistrer » change de rubrique avant la fin de l'enregistrement (démontage
  // qui perd la requête) ou laisse le point allumé.
  it("« Enregistrer » enregistre d'abord, retire le point puis change de rubrique", async () => {
    const { creerGardeBrouillons } = await charger();
    const garde = creerGardeBrouillons();
    const ordre: string[] = [];
    const enregistrer = vi.fn(async () => {
      await Promise.resolve();
      ordre.push("enregistrer");
      return true;
    });
    const allerGlossaire = vi.fn(() => {
      ordre.push("changer");
    });
    garde.declarerBrouillon("donnees", { modifie: true, enregistrer });
    garde.demanderSortie("donnees", { type: "rubrique", cible: "glossaire" }, allerGlossaire);

    const ok = await garde.enregistrer();

    expect(ok).toBe(true);
    expect(ordre).toEqual(["enregistrer", "changer"]);
    expect(garde.aPointDansLeRail("donnees")).toBe(false);
    expect(garde.boiteOuverte()).toBeNull();
  });

  // Bug attrapé : si l'enregistrement échoue (erreur serveur ou validation), la fenêtre change
  // quand même de rubrique et perd la saisie de l'utilisateur.
  it("si « Enregistrer » échoue, reste sur la rubrique et garde la saisie", async () => {
    const { creerGardeBrouillons } = await charger();
    const garde = creerGardeBrouillons();
    const enregistrer = vi.fn(() => Promise.resolve(false));
    const allerGlossaire = vi.fn();
    garde.declarerBrouillon("donnees", { modifie: true, enregistrer });
    garde.demanderSortie("donnees", { type: "rubrique", cible: "glossaire" }, allerGlossaire);

    const ok = await garde.enregistrer();

    expect(ok).toBe(false);
    expect(allerGlossaire).not.toHaveBeenCalled();
    expect(garde.aPointDansLeRail("donnees")).toBe(true);
  });

  // Bug attrapé : la garde ne couvre que le changement de rubrique, pas la fermeture de la fenêtre
  // ni le changement de projet.
  it("ouvre aussi la boîte à la fermeture de la fenêtre ou au changement de projet", async () => {
    const { creerGardeBrouillons } = await charger();
    const garde = creerGardeBrouillons();
    const fermer = vi.fn();
    const changerProjet = vi.fn();
    garde.declarerBrouillon("memoire", {
      modifie: true,
      enregistrer: () => Promise.resolve(true),
    });

    expect(garde.demanderSortie("memoire", { type: "fermer" }, fermer)).toBe(false);
    expect(fermer).not.toHaveBeenCalled();
    expect(garde.boiteOuverte()?.action).toEqual({ type: "fermer" });

    garde.annuler();
    expect(
      garde.demanderSortie("memoire", { type: "projet", cible: "autre-projet" }, changerProjet),
    ).toBe(false);
    expect(changerProjet).not.toHaveBeenCalled();
    expect(garde.boiteOuverte()?.action).toEqual({ type: "projet", cible: "autre-projet" });
  });
});

describe("avertissement à la fermeture du navigateur", () => {
  // Bug attrapé : fermer l'onglet ne prévient pas quand un brouillon existe, ou prévient tout le
  // temps même sans brouillon.
  it("déclenche preventDefault seulement quand une saisie non enregistrée existe", async () => {
    const { gererFermetureNavigateur } = await charger();

    const sansBrouillon = { preventDefault: vi.fn(), returnValue: "initial" };
    expect(gererFermetureNavigateur(false, sansBrouillon)).toBe(false);
    expect(sansBrouillon.preventDefault).not.toHaveBeenCalled();

    const avecBrouillon = { preventDefault: vi.fn(), returnValue: "initial" };
    expect(gererFermetureNavigateur(true, avecBrouillon)).toBe(true);
    expect(avecBrouillon.preventDefault).toHaveBeenCalledTimes(1);
    expect(avecBrouillon.returnValue).toBe("");
  });
});
