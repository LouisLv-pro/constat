import { describe, expect, it } from "vitest";
import * as rubriques from "./rubriques";

// Spec 48 : structure du rail après le lot 3 (ordre, intertitres, rubriques non livrées absentes),
// navigation clavier dans le rail et la recherche, et affichage sous 640 pixels.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/parametres/rail.ts` :
// - `STRUCTURE_RAIL` : les 21 rubriques du tableau de la spec, dans leur ordre exact, avec
//   `{ id, libelle, groupe: "Projet" | "Harnais", intertitre: "Données du projet" | "Suivi" | "Harnais" }` ;
// - `sectionsDuRail(livrees, options)` : range les rubriques livrées (objet `{ id, libelle?, motsCles? }`
//   ou simplement une liste de rubriques livrées) dans l'ordre de `STRUCTURE_RAIL`, sous leurs
//   intertitres ; écarte toute rubrique absente de `livrees`, les sections vides et, sans projet
//   (`avecProjet: false`), le groupe « Projet » ; applique la recherche éventuelle ;
// - `actionClavierRail(idsVisibles, actif, touche)` : `{ focus, ouvrir }` pour `ArrowDown`,
//   `ArrowUp` (boucle aux extrémités), `Enter` (ouvre la rubrique active) et les autres touches ;
// - `tabIndexRail(id, actif, idsVisibles)` : `0` sur une seule rubrique du rail, `-1` ailleurs ;
// - `entreeRechercheRail(idsFiltres, touche)` : rend le premier résultat sur `Enter`, sinon `null` ;
// - `SEUIL_FENETRE_ETROITE` : `640` ; `estFenetreEtroite(largeur)` ;
// - `vueFenetreParametres(largeur, rubriqueOuverte)` : `{ mode: "double" | "liste" | "rubrique",
//   afficherRail, afficherContenu, afficherRetour }`.
//
// Aussi vérifié dans `rubriques.ts` : `IDS_RUBRIQUES` porte `"apparence"` (livrée par cette spec).
// Module `rail.ts` chargé par import dynamique sur chemin variable : tant qu'il manque, chaque test
// échoue à l'exécution sans casser `tsc`.

type GroupeRail = "Projet" | "Harnais";
type IntertitreRail = "Données du projet" | "Suivi" | "Harnais";

interface DefinitionRubrique {
  id: string;
  libelle: string;
  groupe: GroupeRail;
  intertitre: IntertitreRail;
}

interface RubriqueLivree {
  id: string;
  libelle?: string;
  motsCles?: string[];
}

interface SectionRail<R extends RubriqueLivree = RubriqueLivree> {
  groupe: GroupeRail;
  intertitre: IntertitreRail;
  rubriques: R[];
}

interface OptionsRail {
  avecProjet?: boolean;
  recherche?: string;
}

interface ActionClavierRail {
  focus: string | null;
  ouvrir: string | null;
}

interface VueFenetre {
  mode: "double" | "liste" | "rubrique";
  afficherRail: boolean;
  afficherContenu: boolean;
  afficherRetour: boolean;
}

interface ModuleRail {
  STRUCTURE_RAIL: readonly DefinitionRubrique[];
  sectionsDuRail: <R extends RubriqueLivree>(
    livrees: readonly R[],
    options?: OptionsRail,
  ) => SectionRail<R>[];
  actionClavierRail: (
    idsVisibles: readonly string[],
    actif: string | null,
    touche: string,
  ) => ActionClavierRail;
  tabIndexRail: (id: string, actif: string | null, idsVisibles: readonly string[]) => 0 | -1;
  entreeRechercheRail: (idsFiltres: readonly string[], touche: string) => string | null;
  SEUIL_FENETRE_ETROITE: number;
  estFenetreEtroite: (largeur: number) => boolean;
  vueFenetreParametres: (largeur: number, rubriqueOuverte: string | null) => VueFenetre;
}

const CHEMIN = "./rail";

async function charger(): Promise<ModuleRail> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleRail;
}

const TABLEAU_ATTENDU: DefinitionRubrique[] = [
  { id: "donnees", libelle: "Données", groupe: "Projet", intertitre: "Données du projet" },
  { id: "glossaire", libelle: "Glossaire", groupe: "Projet", intertitre: "Données du projet" },
  { id: "metriques", libelle: "Métriques", groupe: "Projet", intertitre: "Données du projet" },
  {
    id: "requetes-certifiees",
    libelle: "Requêtes certifiées",
    groupe: "Projet",
    intertitre: "Données du projet",
  },
  {
    id: "contexte-metier",
    libelle: "Contexte métier",
    groupe: "Projet",
    intertitre: "Données du projet",
  },
  {
    id: "connaissances",
    libelle: "Connaissances",
    groupe: "Projet",
    intertitre: "Données du projet",
  },
  { id: "marque", libelle: "Marque", groupe: "Projet", intertitre: "Données du projet" },
  { id: "memoire", libelle: "Mémoire", groupe: "Projet", intertitre: "Données du projet" },
  {
    id: "automatisations",
    libelle: "Automatisations",
    groupe: "Projet",
    intertitre: "Données du projet",
  },
  { id: "contexte", libelle: "Contexte", groupe: "Projet", intertitre: "Suivi" },
  { id: "journal", libelle: "Journal", groupe: "Projet", intertitre: "Suivi" },
  { id: "confidentialite", libelle: "Confidentialité", groupe: "Projet", intertitre: "Suivi" },
  { id: "general", libelle: "Général", groupe: "Harnais", intertitre: "Harnais" },
  { id: "modeles", libelle: "Modèles", groupe: "Harnais", intertitre: "Harnais" },
  // Spec 72 : « Fournisseurs » après « Modèles », « Clés » devient « Services ».
  { id: "fournisseurs", libelle: "Fournisseurs", groupe: "Harnais", intertitre: "Harnais" },
  { id: "cles", libelle: "Services", groupe: "Harnais", intertitre: "Harnais" },
  { id: "usage-et-cout", libelle: "Usage et coût", groupe: "Harnais", intertitre: "Harnais" },
  { id: "skills", libelle: "Skills", groupe: "Harnais", intertitre: "Harnais" },
  { id: "agents", libelle: "Agents", groupe: "Harnais", intertitre: "Harnais" },
  { id: "apparence", libelle: "Apparence", groupe: "Harnais", intertitre: "Harnais" },
  { id: "raccourcis", libelle: "Raccourcis", groupe: "Harnais", intertitre: "Harnais" },
  { id: "a-propos", libelle: "À propos", groupe: "Harnais", intertitre: "Harnais" },
];

describe("structure du rail après le lot 3", () => {
  // Bug attrapé : une rubrique du tableau est oubliée, déplacée ou rangée sous le mauvais intertitre.
  it("déclare les 21 rubriques dans l'ordre exact du tableau et sous leurs intertitres", async () => {
    const { STRUCTURE_RAIL } = await charger();

    expect(STRUCTURE_RAIL).toEqual(TABLEAU_ATTENDU);
  });

  // Bug attrapé : les rubriques sont rendues dans l'ordre d'enregistrement au lieu de l'ordre du
  // tableau, ou le groupe Projet n'est pas scindé en « Données du projet » et « Suivi ».
  it("range toutes les rubriques livrées sous « Données du projet », « Suivi » et « Harnais »", async () => {
    const { sectionsDuRail } = await charger();
    const desordre = [...TABLEAU_ATTENDU].reverse().map((r) => ({ id: r.id, libelle: r.libelle }));

    const sections = sectionsDuRail(desordre, { avecProjet: true });

    expect(sections.map((s) => s.intertitre)).toEqual(["Données du projet", "Suivi", "Harnais"]);
    expect(sections[0]?.rubriques.map((r) => r.id)).toEqual([
      "donnees",
      "glossaire",
      "metriques",
      "requetes-certifiees",
      "contexte-metier",
      "connaissances",
      "marque",
      "memoire",
      "automatisations",
    ]);
    expect(sections[1]?.rubriques.map((r) => r.id)).toEqual([
      "contexte",
      "journal",
      "confidentialite",
    ]);
    expect(sections[2]?.rubriques.map((r) => r.id)).toEqual([
      "general",
      "modeles",
      "fournisseurs",
      "cles",
      "usage-et-cout",
      "skills",
      "agents",
      "apparence",
      "raccourcis",
      "a-propos",
    ]);
  });

  // Bug attrapé : une rubrique dont la spec n'est pas encore livrée apparaît vide dans le rail, ou
  // l'intertitre « Suivi » reste affiché sans aucune rubrique dessous.
  it("omet toute rubrique dont la spec n'est pas livrée ainsi que les intertitres vides", async () => {
    const { sectionsDuRail } = await charger();
    const livrees = [
      { id: "donnees", libelle: "Données" },
      { id: "marque", libelle: "Marque" },
      { id: "general", libelle: "Général" },
      { id: "apparence", libelle: "Apparence" },
      { id: "a-propos", libelle: "À propos" },
    ];

    const sections = sectionsDuRail(livrees, { avecProjet: true });

    expect(sections.map((s) => s.intertitre)).toEqual(["Données du projet", "Harnais"]);
    expect(sections.flatMap((s) => s.rubriques.map((r) => r.id))).toEqual([
      "donnees",
      "marque",
      "general",
      "apparence",
      "a-propos",
    ]);
  });

  // Bug attrapé : sans projet ouvert, « Suivi » (qui appartient au groupe Projet) reste visible.
  it("sans projet ouvert, ne montre que « Harnais » et masque « Données du projet » et « Suivi »", async () => {
    const { sectionsDuRail } = await charger();
    const livrees = TABLEAU_ATTENDU.map((r) => ({ id: r.id, libelle: r.libelle }));

    const sections = sectionsDuRail(livrees, { avecProjet: false });

    expect(sections.map((s) => s.intertitre)).toEqual(["Harnais"]);
    expect(sections[0]?.rubriques.map((r) => r.id)).toContain("apparence");
    expect(sections[0]?.rubriques.map((r) => r.id)).not.toContain("journal");
  });

  // Bug attrapé : la recherche dans le rail ne filtre pas les nouvelles rubriques ou ignore les accents.
  it("filtre les sections par libellé et mots-clés sans casse ni accent", async () => {
    const { sectionsDuRail } = await charger();
    const livrees = [
      { id: "donnees", libelle: "Données", motsCles: ["sources"] },
      { id: "apparence", libelle: "Apparence", motsCles: ["thème", "sombre", "clair"] },
      { id: "a-propos", libelle: "À propos", motsCles: ["versions"] },
    ];

    const parMotCle = sectionsDuRail(livrees, { avecProjet: true, recherche: "theme" });
    const rien = sectionsDuRail(livrees, { avecProjet: true, recherche: "inexistant" });

    expect(parMotCle.map((s) => s.intertitre)).toEqual(["Harnais"]);
    expect(parMotCle[0]?.rubriques.map((r) => r.id)).toEqual(["apparence"]);
    expect(rien).toEqual([]);
  });

  // Bug attrapé : la rubrique « Apparence » livrée par la spec 48 manque dans `IDS_RUBRIQUES`
  // (les liens directs l'ignoreraient).
  it("déclare la rubrique « apparence » dans IDS_RUBRIQUES entre agents et a-propos", () => {
    const ids = [...rubriques.IDS_RUBRIQUES] as string[];

    expect(ids).toContain("apparence");
    expect(ids.indexOf("agents")).toBeLessThan(ids.indexOf("apparence"));
    expect(ids.indexOf("apparence")).toBeLessThan(ids.indexOf("a-propos"));
  });
});

describe("clavier dans le rail et la recherche", () => {
  const VISIBLES = ["donnees", "glossaire", "general", "apparence"];

  // Bug attrapé : les flèches ne déplacent pas le focus dans le rail ou ne bouclent pas aux bornes.
  it("flèche bas et flèche haut parcourent les rubriques visibles sans ouvrir avant Entrée", async () => {
    const { actionClavierRail } = await charger();

    expect(actionClavierRail(VISIBLES, "donnees", "ArrowDown")).toEqual({
      focus: "glossaire",
      ouvrir: null,
    });
    expect(actionClavierRail(VISIBLES, "apparence", "ArrowDown")).toEqual({
      focus: "donnees",
      ouvrir: null,
    });
    expect(actionClavierRail(VISIBLES, "donnees", "ArrowUp")).toEqual({
      focus: "apparence",
      ouvrir: null,
    });
    expect(actionClavierRail(VISIBLES, "general", "ArrowUp")).toEqual({
      focus: "glossaire",
      ouvrir: null,
    });
  });

  // Bug attrapé : Entrée dans le rail n'ouvre pas la rubrique focalisée, ou ouvre une autre rubrique.
  it("Entrée ouvre la rubrique focalisée dans le rail", async () => {
    const { actionClavierRail } = await charger();

    expect(actionClavierRail(VISIBLES, "apparence", "Enter")).toEqual({
      focus: "apparence",
      ouvrir: "apparence",
    });
  });

  // Bug attrapé : une liste vide ou une touche étrangère (`Tab`, lettre) lève ou ouvre à tort.
  it("reste inerte sur une liste vide ou sur une autre touche", async () => {
    const { actionClavierRail } = await charger();

    expect(actionClavierRail([], "donnees", "ArrowDown")).toEqual({ focus: null, ouvrir: null });
    expect(actionClavierRail([], null, "Enter")).toEqual({ focus: null, ouvrir: null });
    expect(actionClavierRail(VISIBLES, "glossaire", "Tab")).toEqual({
      focus: "glossaire",
      ouvrir: null,
    });
  });

  // Bug attrapé : chaque bouton du rail reste à tabIndex 0 (21 appuis de Tab pour sortir du rail).
  it("rend tabIndex 0 sur la seule rubrique active du rail et -1 sur toutes les autres", async () => {
    const { tabIndexRail } = await charger();

    expect(VISIBLES.map((id) => tabIndexRail(id, "general", VISIBLES))).toEqual([-1, -1, 0, -1]);
    // Si la rubrique active n'est plus dans la liste filtrée, la première visible prend le relais.
    expect(VISIBLES.map((id) => tabIndexRail(id, "disparue", VISIBLES))).toEqual([0, -1, -1, -1]);
  });

  // Bug attrapé : Entrée dans le champ de recherche ne fait rien ou ouvre un mauvais résultat.
  it("Entrée dans la recherche ouvre le premier résultat et ne fait rien sans résultat", async () => {
    const { entreeRechercheRail } = await charger();

    expect(entreeRechercheRail(["apparence", "a-propos"], "Enter")).toBe("apparence");
    expect(entreeRechercheRail([], "Enter")).toBeNull();
    expect(entreeRechercheRail(["apparence"], "Escape")).toBeNull();
  });
});

describe("fenêtre étroite sous 640 pixels", () => {
  // Bug attrapé : seuil décalé (640 traité comme étroit ou 639 traité comme large).
  it("distingue strictement sous 640 pixels et à partir de 640 pixels", async () => {
    const { SEUIL_FENETRE_ETROITE, estFenetreEtroite } = await charger();

    expect(SEUIL_FENETRE_ETROITE).toBe(640);
    expect(estFenetreEtroite(639)).toBe(true);
    expect(estFenetreEtroite(600)).toBe(true);
    expect(estFenetreEtroite(640)).toBe(false);
    expect(estFenetreEtroite(960)).toBe(false);
  });

  // Bug attrapé : sous 640 px, rail et contenu restent côte à côte (défilement horizontal), ou
  // le bouton de retour manque quand une rubrique est ouverte.
  it("affiche le rail en liste seule sans rubrique ouverte, puis la rubrique avec retour", async () => {
    const { vueFenetreParametres } = await charger();

    expect(vueFenetreParametres(600, null)).toEqual({
      mode: "liste",
      afficherRail: true,
      afficherContenu: false,
      afficherRetour: false,
    });
    expect(vueFenetreParametres(600, "donnees")).toEqual({
      mode: "rubrique",
      afficherRail: false,
      afficherContenu: true,
      afficherRetour: true,
    });
  });

  // Bug attrapé : à 640 px et au-delà, le bouton de retour ou la vue liste s'affichent à tort.
  it("affiche rail et contenu côte à côte sans bouton retour dès 640 pixels", async () => {
    const { vueFenetreParametres } = await charger();

    expect(vueFenetreParametres(640, "donnees")).toEqual({
      mode: "double",
      afficherRail: true,
      afficherContenu: true,
      afficherRetour: false,
    });
    expect(vueFenetreParametres(960, null)).toEqual({
      mode: "double",
      afficherRail: true,
      afficherContenu: true,
      afficherRetour: false,
    });
  });
});
