import { afterEach, describe, expect, it, vi } from "vitest";
import { cheminCorrespondant } from "@/features/visionneuse/navigation";
import type { Diapositive } from "@/features/visionneuse/types";
import * as projets from "@/lib/projets";

// Spec 47, « Comparer deux versions » et appels `lib/projets.ts` (`comparerVersions`,
// `restaurerVersion`, `exporterMethode`), synchronisée par chemin (spec 55). Logique pure de
// `features/support/comparaison.ts` :
// - `listerDifferences(comparaison)` : ne garde que les textes dont l'état diffère de `inchange`,
//   dans l'ordre, chacun sous la forme `{ chemin, etat, libelle, avant, apres }` ;
// - `cheminDeDifference(entree, diapositivesA, diapositivesB)` : chemin de la diapositive qui
//   montre le texte, dans la version où il existe ; les deux diaporamas partagent ce chemin et
//   l'autre affiche le même ou son plus proche parent (`cheminCorrespondant`) ;
// - `analysesChangees(comparaison)` : les analyses dont `etat === "changee"`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type EtatTexte = "inchange" | "modifie" | "ajoute" | "retire";

interface DiffTexte {
  chemin: string;
  etat: EtatTexte;
  avant: string | null;
  apres: string | null;
}

interface DiffAnalyse {
  id: string;
  etat: "inchangee" | "changee";
  lignes_avant: number | null;
  lignes_apres: number | null;
}

interface ComparaisonVersions {
  version_a: number;
  version_b: number;
  textes: DiffTexte[];
  analyses: DiffAnalyse[];
  structure: {
    sections_avant: number;
    sections_apres: number;
    diapositives_avant: number;
    diapositives_apres: number;
  };
}

interface EntreeDifference {
  chemin: string;
  etat: Exclude<EtatTexte, "inchange">;
  libelle: string;
  avant: string | null;
  apres: string | null;
}

interface ModuleComparaison {
  listerDifferences: (comparaison: ComparaisonVersions) => EntreeDifference[];
  cheminDeDifference: (
    entree: Pick<EntreeDifference, "chemin" | "etat">,
    diapositivesA: readonly Diapositive[] | null,
    diapositivesB: readonly Diapositive[] | null,
  ) => string | null;
  analysesChangees: (comparaison: ComparaisonVersions) => DiffAnalyse[];
}

const CHEMIN = "./comparaison";

async function charger(): Promise<ModuleComparaison> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleComparaison;
}

function clientSimule(...sorties: unknown[]) {
  const wait = vi.fn();
  for (const sortie of sorties) {
    wait.mockResolvedValueOnce(sortie);
  }
  projets.definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => projets.definirClient(undefined));

const COMPARAISON_MEME_STRUCTURE: ComparaisonVersions = {
  version_a: 1,
  version_b: 2,
  textes: [
    { chemin: "titre", etat: "inchange", avant: "Bilan", apres: "Bilan" },
    { chemin: "sous_titre", etat: "modifie", avant: "T1", apres: "T2" },
    { chemin: "sections[0].titre", etat: "inchange", avant: "Ventes", apres: "Ventes" },
    {
      chemin: "sections[0].diapositives[0].titre",
      etat: "inchange",
      avant: "Paris mène",
      apres: "Paris mène",
    },
    {
      chemin: "sections[0].diapositives[1].titre",
      etat: "modifie",
      avant: "Lyon gagne 12 %",
      apres: "Lyon gagne 9 %",
    },
    {
      chemin: "sections[0].diapositives[1].commentaire",
      etat: "inchange",
      avant: "Évolution régulière.",
      apres: "Évolution régulière.",
    },
    {
      chemin: "conclusion[0]",
      etat: "modifie",
      avant: "Renforcer Lille",
      apres: "Soutenir Lyon",
    },
  ],
  analyses: [
    { id: "ca-par-ville", etat: "changee", lignes_avant: 3, lignes_apres: 3 },
    { id: "surfaces", etat: "inchangee", lignes_avant: 3, lignes_apres: 3 },
  ],
  structure: {
    sections_avant: 1,
    sections_apres: 1,
    diapositives_avant: 2,
    diapositives_apres: 2,
  },
};

// Version B insère une diapositive en fin de section 0 : la section 1 et la conclusion se décalent
// de +1 dans la vue B par rapport à la vue A.
const COMPARAISON_DECALE: ComparaisonVersions = {
  version_a: 1,
  version_b: 2,
  textes: [
    { chemin: "titre", etat: "inchange", avant: "Bilan", apres: "Bilan" },
    { chemin: "sections[0].titre", etat: "inchange", avant: "Ventes", apres: "Ventes" },
    {
      chemin: "sections[0].diapositives[0].titre",
      etat: "inchange",
      avant: "Paris mène",
      apres: "Paris mène",
    },
    {
      chemin: "sections[0].diapositives[1].titre",
      etat: "ajoute",
      avant: null,
      apres: "Nouvelle diapo sur les marges",
    },
    { chemin: "sections[1].titre", etat: "inchange", avant: "Magasins", apres: "Magasins" },
    {
      chemin: "sections[1].diapositives[0].titre",
      etat: "modifie",
      avant: "Paris a le plus grand magasin",
      apres: "Lyon agrandit son magasin",
    },
    {
      chemin: "conclusion[0]",
      etat: "modifie",
      avant: "Action A",
      apres: "Action B",
    },
  ],
  analyses: [
    { id: "ca-par-ville", etat: "inchangee", lignes_avant: 3, lignes_apres: 3 },
    { id: "marges", etat: "changee", lignes_avant: null, lignes_apres: 5 },
  ],
  structure: {
    sections_avant: 2,
    sections_apres: 2,
    diapositives_avant: 2,
    diapositives_apres: 3,
  },
};

describe("listerDifferences", () => {
  // Bug attrapé : la liste montre aussi les textes inchangés, perd l'ordre ou le libellé lisible.
  it("ne garde que les différences, dans l'ordre, avec un libellé lisible", async () => {
    const { listerDifferences } = await charger();

    expect(listerDifferences(COMPARAISON_MEME_STRUCTURE)).toEqual([
      {
        chemin: "sous_titre",
        etat: "modifie",
        libelle: "Sous-titre du support",
        avant: "T1",
        apres: "T2",
      },
      {
        chemin: "sections[0].diapositives[1].titre",
        etat: "modifie",
        libelle: "Diapositive 2 : titre",
        avant: "Lyon gagne 12 %",
        apres: "Lyon gagne 9 %",
      },
      {
        chemin: "conclusion[0]",
        etat: "modifie",
        libelle: "Conclusion, action 1",
        avant: "Renforcer Lille",
        apres: "Soutenir Lyon",
      },
    ]);
  });

  // Cas voisin où rien n'a changé : liste vide.
  it("rend une liste vide quand tous les textes sont inchangés", async () => {
    const { listerDifferences } = await charger();
    const identique: ComparaisonVersions = {
      ...COMPARAISON_MEME_STRUCTURE,
      textes: COMPARAISON_MEME_STRUCTURE.textes.map((t) => ({
        ...t,
        etat: "inchange",
        apres: t.avant,
      })),
    };

    expect(listerDifferences(identique)).toEqual([]);
  });
});

function preuve(chemin: string): Diapositive {
  return {
    gabarit: "preuve",
    chemin,
    titre: "t",
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe: false,
    polarite: null,
    mesure: null,
    graphiques: [],
  };
}

// Supports de `COMPARAISON_DECALE` : B insère `sections[0].diapositives[1]`, ce qui décale tous
// les numéros suivants d'une place.
const DIAPOSITIVES_A: Diapositive[] = [
  { gabarit: "couverture", chemin: "couverture" },
  { gabarit: "sommaire", chemin: "sommaire", sections: ["Ventes", "Magasins"] },
  { gabarit: "intercalaire", chemin: "sections[0]", titre: "Ventes" },
  preuve("sections[0].diapositives[0]"),
  { gabarit: "intercalaire", chemin: "sections[1]", titre: "Magasins" },
  preuve("sections[1].diapositives[0]"),
  { gabarit: "conclusion", chemin: "conclusion", actions: ["Action A"] },
];
const DIAPOSITIVES_B: Diapositive[] = [
  ...DIAPOSITIVES_A.slice(0, 4),
  preuve("sections[0].diapositives[1]"),
  ...DIAPOSITIVES_A.slice(4),
];

describe("synchronisation par chemin", () => {
  // Bug attrapé (ancienne numérotation supposée) : la diapositive 6 de A est la 7 de B ; naviguer
  // par numéro montre deux diapositives différentes côte à côte.
  it("montre la même diapositive dans les deux versions malgré un décalage de numéro", () => {
    const chemin = "sections[1].diapositives[0]";

    expect(cheminCorrespondant(DIAPOSITIVES_A, chemin)).toBe(chemin);
    expect(cheminCorrespondant(DIAPOSITIVES_B, chemin)).toBe(chemin);
    expect(DIAPOSITIVES_A.findIndex((d) => d.chemin === chemin)).not.toBe(
      DIAPOSITIVES_B.findIndex((d) => d.chemin === chemin),
    );
  });

  // Bug attrapé : une diapositive absente d'une version laisse l'autre vue sur la couverture.
  it("affiche le plus proche parent dans la version qui n'a pas la diapositive", () => {
    expect(cheminCorrespondant(DIAPOSITIVES_A, "sections[0].diapositives[1]")).toBe("sections[0]");
  });
});

describe("cheminDeDifference", () => {
  // Bug attrapé : une différence est cherchée par son texte ou par un numéro, au lieu du chemin.
  it("ouvre la diapositive du texte, la même dans les deux versions", async () => {
    const { cheminDeDifference } = await charger();

    expect(
      cheminDeDifference(
        { chemin: "sections[1].diapositives[0].titre", etat: "modifie" },
        DIAPOSITIVES_A,
        DIAPOSITIVES_B,
      ),
    ).toBe("sections[1].diapositives[0]");
    expect(
      cheminDeDifference(
        { chemin: "conclusion[0]", etat: "modifie" },
        DIAPOSITIVES_A,
        DIAPOSITIVES_B,
      ),
    ).toBe("conclusion");
    expect(
      cheminDeDifference({ chemin: "sous_titre", etat: "modifie" }, DIAPOSITIVES_A, DIAPOSITIVES_B),
    ).toBe("couverture");
  });

  // Bug attrapé : un texte ajouté ou retiré n'ouvre rien parce qu'on ne le cherche que dans une
  // version.
  it("cherche un ajout dans la nouvelle version et un retrait dans l'ancienne", async () => {
    const { cheminDeDifference } = await charger();
    const chemin = "sections[0].diapositives[1].titre";

    expect(cheminDeDifference({ chemin, etat: "ajoute" }, DIAPOSITIVES_A, DIAPOSITIVES_B)).toBe(
      "sections[0].diapositives[1]",
    );
    expect(cheminDeDifference({ chemin, etat: "retire" }, DIAPOSITIVES_B, DIAPOSITIVES_A)).toBe(
      "sections[0].diapositives[1]",
    );
  });

  it("ne rend rien tant qu'aucune version chargée ne montre le texte", async () => {
    const { cheminDeDifference } = await charger();
    const chemin = "sections[0].diapositives[1].titre";

    expect(cheminDeDifference({ chemin, etat: "ajoute" }, null, null)).toBeNull();
    expect(cheminDeDifference({ chemin, etat: "ajoute" }, DIAPOSITIVES_A, null)).toBeNull();
  });
});

describe("analysesChangees", () => {
  // Bug attrapé : les analyses inchangées encombrent la liste des différences, ou une analyse aux
  // lignes égales mais données changées est filtrée à tort.
  it("ne garde que les analyses dont les données ont changé", async () => {
    const { analysesChangees } = await charger();

    expect(analysesChangees(COMPARAISON_MEME_STRUCTURE)).toEqual([
      { id: "ca-par-ville", etat: "changee", lignes_avant: 3, lignes_apres: 3 },
    ]);
    expect(analysesChangees(COMPARAISON_DECALE)).toEqual([
      { id: "marges", etat: "changee", lignes_avant: null, lignes_apres: 5 },
    ]);
  });
});

describe("appels lib/projets.ts de la spec 47", () => {
  // Bug attrapé : actions mal nommées ou mauvais noms d'arguments (`versionA` au lieu de
  // `version_a`) envoyés au graphe `projet`.
  it("expose comparerVersions, restaurerVersion et exporterMethode vers les actions du graphe", async () => {
    const wait = clientSimule(
      { ok: true, erreur: null, resultat: COMPARAISON_MEME_STRUCTURE },
      {
        ok: true,
        erreur: null,
        resultat: { support: "bilan", version: 3, origine: "restauration" },
      },
      { ok: true, erreur: null, resultat: { markdown: "# Méthode" } },
    );
    const lib = projets as unknown as Record<string, (...args: unknown[]) => Promise<unknown>>;
    expect(lib.comparerVersions, "lib/projets.ts doit exporter comparerVersions").toBeTypeOf(
      "function",
    );
    expect(lib.restaurerVersion, "lib/projets.ts doit exporter restaurerVersion").toBeTypeOf(
      "function",
    );
    expect(lib.exporterMethode, "lib/projets.ts doit exporter exporterMethode").toBeTypeOf(
      "function",
    );

    expect(await lib.comparerVersions!("ventes", "bilan", 1, 2)).toEqual(
      COMPARAISON_MEME_STRUCTURE,
    );
    expect(await lib.restaurerVersion!("ventes", "bilan", 1)).toMatchObject({
      version: 3,
      origine: "restauration",
    });
    expect(await lib.exporterMethode!("ventes", "bilan", 2)).toBe("# Méthode");

    const entrees = wait.mock.calls.map((appel) => (appel[2] as { input: unknown }).input);
    expect(entrees).toEqual([
      {
        action: "comparer_versions",
        projet: "ventes",
        support: "bilan",
        version_a: 1,
        version_b: 2,
      },
      { action: "restaurer_version", projet: "ventes", support: "bilan", version: 1 },
      { action: "exporter_methode", projet: "ventes", support: "bilan", version: 2 },
    ]);
  });
});
