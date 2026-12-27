import { describe, expect, it } from "vitest";

// Spec 53 (interface) : relecture champ par champ d'un import de contrat (ODCS ou dbt).
//
// Forme fixée par ces tests (la spec réemploie la relecture de la spec 20 et ajoute la règle
// d'origine `utilisateur`), module pur `./relectureImport` :
// - `elementsImportARelire(contrat, proposition)` : liste d'éléments `{ chemin, actuel, propose,
//   coche }` dans l'ordre : source (`titre`, `description`, `grain`), `cle`, colonnes
//   (`colonnes.<nom>.libelle`, `colonnes.<nom>.description`, `colonnes.<nom>.sensible` pour
//   `sensible: true` seulement), puis `tests.<index>`.
//   Règles de coche par défaut :
//   * champ texte (`titre`, `description`, `grain`, `libelle`, `description` de colonne) : coché
//     si la valeur actuelle est vide, décoché si déjà rempli ;
//   * `cle` : décoché si `contrat.origine_cle === "utilisateur"`, coché sinon ;
//   * `colonnes.<nom>.sensible` : seulement si la proposition porte `sensible: true` et que la
//     colonne n'est pas déjà sensible ; décoché si `colonne.origines?.sensible === "utilisateur"`,
//     coché sinon ;
//   * `tests.<index>` : coché par défaut ;
//   * jamais de `sensible: false` ni de `role` dans les éléments rendus.
// - `appliquerSelectionImport(contrat, elements)` : copie du contrat où seuls les éléments cochés
//   sont appliqués (les tests cochés s'ajoutent aux tests existants sans les écraser) ; ne modifie
//   pas le contrat reçu.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas `tsc`.

interface TestImport {
  id?: number;
  type: string;
  severite: "bloquant" | "avertissement";
  colonne?: string;
  colonnes?: string[];
  valeurs?: string[];
  minimum?: number;
}

interface ColonneContrat {
  nom: string;
  libelle: string;
  description: string;
  role: string;
  unite: string;
  agregation: string;
  sensible: boolean;
  origines?: Record<string, string>;
}

interface ContratImport {
  table: string;
  titre: string;
  description: string;
  grain: string;
  cle: string[];
  origine_cle: string;
  tests: TestImport[];
  colonnes: ColonneContrat[];
}

interface PropositionImport {
  source: { titre?: string; description?: string; grain?: string };
  colonnes: {
    nom: string;
    libelle?: string;
    description?: string;
    sensible?: boolean;
    role?: string;
    synonymes?: string[];
  }[];
  cle: string[];
  tests: TestImport[];
  rejets: string[];
}

interface ElementImport {
  chemin: string;
  actuel: unknown;
  propose: unknown;
  coche: boolean;
}

interface ModuleRelectureImport {
  elementsImportARelire: (
    contrat: ContratImport,
    proposition: PropositionImport,
  ) => ElementImport[];
  appliquerSelectionImport: <C extends ContratImport>(contrat: C, elements: ElementImport[]) => C;
}

const CHEMIN = "./relectureImport";

async function charger(): Promise<ModuleRelectureImport> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleRelectureImport>;
  return module as ModuleRelectureImport;
}

function contratDeBase(): ContratImport {
  return {
    table: "ventes",
    titre: "Ventes 2026",
    description: "",
    grain: "",
    cle: ["ville_id"],
    origine_cle: "utilisateur",
    tests: [{ id: 1, type: "lignes_min", severite: "avertissement", minimum: 1 }],
    colonnes: [
      {
        nom: "ville_id",
        libelle: "",
        description: "",
        role: "identifiant",
        unite: "",
        agregation: "aucune",
        sensible: false,
        origines: { role: "regle", agregation: "regle", sensible: "utilisateur" },
      },
      {
        nom: "statut",
        libelle: "",
        description: "",
        role: "dimension",
        unite: "",
        agregation: "aucune",
        sensible: false,
        origines: { role: "regle", agregation: "regle", sensible: "regle" },
      },
      {
        nom: "ca",
        libelle: "CA",
        description: "",
        role: "mesure",
        unite: "k€",
        agregation: "somme",
        sensible: false,
        origines: { role: "utilisateur", agregation: "regle", sensible: "regle" },
      },
      {
        nom: "email",
        libelle: "",
        description: "",
        role: "dimension",
        unite: "",
        agregation: "aucune",
        sensible: true,
        origines: { role: "regle", agregation: "regle", sensible: "regle" },
      },
    ],
  };
}

function propositionDeBase(): PropositionImport {
  return {
    source: {
      titre: "Ventes mensuelles",
      description: "Ventes consolidées par ville.",
      grain: "une ligne = une ville et un mois",
    },
    cle: ["ville_id", "jour"],
    colonnes: [
      { nom: "ville_id", libelle: "Ville", sensible: true },
      { nom: "statut", libelle: "Statut", description: "État final.", sensible: true },
      { nom: "ca", libelle: "Chiffre d'affaires", description: "Montant HT." },
      { nom: "email", libelle: "Courriel", sensible: false },
    ],
    tests: [{ type: "non_nul", severite: "bloquant", colonne: "ca" }],
    rejets: [],
  };
}

function element(elements: ElementImport[], chemin: string): ElementImport {
  const trouve = elements.find((e) => e.chemin === chemin);
  if (!trouve) throw new Error(`élément absent : ${chemin}`);
  return trouve;
}

describe("elementsImportARelire", () => {
  // Bug attrapé : un champ d'origine `utilisateur` (`cle`, `sensible`) est coché par défaut et
  // écrase une décision explicite de l'utilisateur à l'application de l'import.
  it("décoche par défaut un champ d'origine utilisateur (clé et sensible)", async () => {
    const { elementsImportARelire } = await charger();

    const elements = elementsImportARelire(contratDeBase(), propositionDeBase());

    expect(element(elements, "cle").coche).toBe(false);
    expect(element(elements, "colonnes.ville_id.sensible").coche).toBe(false);
  });

  // Bug attrapé : un champ d'origine `regle` ou un champ texte vide est décoché par défaut,
  // obligeant l'utilisateur à tout recocher à la main.
  it("coche par défaut un champ d'origine regle, un texte vide et un test proposé", async () => {
    const { elementsImportARelire } = await charger();
    const contrat = contratDeBase();
    contrat.origine_cle = "regle";

    const elements = elementsImportARelire(contrat, propositionDeBase());

    expect(element(elements, "cle").coche).toBe(true);
    expect(element(elements, "description").coche).toBe(true);
    expect(element(elements, "grain").coche).toBe(true);
    expect(element(elements, "colonnes.statut.sensible").coche).toBe(true);
    expect(element(elements, "colonnes.ca.description").coche).toBe(true);
    expect(element(elements, "tests.0").coche).toBe(true);
  });

  // Bug attrapé : un champ texte déjà rempli (`titre`, `ca.libelle`) est coché par défaut.
  it("décoche par défaut un champ texte déjà rempli", async () => {
    const { elementsImportARelire } = await charger();

    const elements = elementsImportARelire(contratDeBase(), propositionDeBase());

    expect(element(elements, "titre")).toMatchObject({
      actuel: "Ventes 2026",
      propose: "Ventes mensuelles",
      coche: false,
    });
    expect(element(elements, "colonnes.ca.libelle").coche).toBe(false);
  });

  // Bug attrapé : une proposition qui contient `sensible: false` ou `role` apparaît dans la
  // relecture et permet à l'import d'affaiblir le contrat.
  it("ne propose jamais de retirer sensible ni de changer un rôle", async () => {
    const { elementsImportARelire } = await charger();
    const proposition = propositionDeBase();
    proposition.colonnes.push({ nom: "ca", role: "dimension" });

    const chemins = elementsImportARelire(contratDeBase(), proposition).map((e) => e.chemin);

    expect(chemins).not.toContain("colonnes.email.sensible");
    expect(chemins).not.toContain("colonnes.ca.role");
  });
});

describe("appliquerSelectionImport", () => {
  // Bug attrapé : tous les champs proposés sont appliqués sans tenir compte des cases, ou les
  // tests existants sont écrasés au lieu d'être conservés, ou le contrat reçu est muté en place.
  it("n'applique que les champs cochés et ne modifie pas le contrat reçu", async () => {
    const { elementsImportARelire, appliquerSelectionImport } = await charger();
    const contrat = contratDeBase();
    const avant = structuredClone(contrat);
    const elements = elementsImportARelire(contrat, propositionDeBase()).map((e) =>
      e.chemin === "grain" ? { ...e, coche: false } : e,
    );

    const resultat = appliquerSelectionImport(contrat, elements);

    expect(contrat).toEqual(avant);
    expect(resultat.titre).toBe("Ventes 2026"); // déjà rempli, décoché par défaut
    expect(resultat.description).toBe("Ventes consolidées par ville.");
    expect(resultat.grain).toBe(""); // décoché à la main
    expect(resultat.cle).toEqual(["ville_id"]); // origine utilisateur, décoché par défaut
    const villeId = resultat.colonnes.find((c) => c.nom === "ville_id");
    const statut = resultat.colonnes.find((c) => c.nom === "statut");
    const ca = resultat.colonnes.find((c) => c.nom === "ca");
    const email = resultat.colonnes.find((c) => c.nom === "email");
    expect(villeId?.sensible).toBe(false); // origine utilisateur, décoché
    expect(statut?.sensible).toBe(true); // origine regle, coché
    expect(ca?.libelle).toBe("CA"); // déjà rempli, décoché
    expect(ca?.description).toBe("Montant HT."); // vide, coché
    expect(email?.sensible).toBe(true); // jamais retiré
    expect(resultat.tests).toHaveLength(2); // test existant gardé + test coché ajouté
  });

  // Bug attrapé : un champ d'origine `utilisateur` reste ignoré même quand l'utilisateur le coche.
  it("applique un champ d'origine utilisateur si l'utilisateur le coche explicitement", async () => {
    const { elementsImportARelire, appliquerSelectionImport } = await charger();
    const contrat = contratDeBase();
    const elements = elementsImportARelire(contrat, propositionDeBase()).map((e) =>
      e.chemin === "cle" || e.chemin === "colonnes.ville_id.sensible" ? { ...e, coche: true } : e,
    );

    const resultat = appliquerSelectionImport(contrat, elements);

    expect(resultat.cle).toEqual(["ville_id", "jour"]);
    expect(resultat.colonnes.find((c) => c.nom === "ville_id")?.sensible).toBe(true);
  });

  // Bug attrapé : une sélection entièrement décochée modifie quand même le contrat.
  it("sans aucun élément coché rend le contrat inchangé", async () => {
    const { elementsImportARelire, appliquerSelectionImport } = await charger();
    const contrat = contratDeBase();
    const elements = elementsImportARelire(contrat, propositionDeBase()).map((e) => ({
      ...e,
      coche: false,
    }));

    expect(appliquerSelectionImport(contrat, elements)).toEqual(contrat);
  });

  // Bug attrapé : un nom de colonne contenant un point (`prix.ht`) est découpé sur le premier
  // point et n'applique pas le libellé à la bonne colonne.
  it("gère un nom de colonne contenant un point", async () => {
    const { elementsImportARelire, appliquerSelectionImport } = await charger();
    const contrat: ContratImport = {
      ...contratDeBase(),
      colonnes: [
        {
          nom: "prix.ht",
          libelle: "",
          description: "",
          role: "mesure",
          unite: "€",
          agregation: "moyenne",
          sensible: false,
          origines: { role: "regle", agregation: "regle", sensible: "regle" },
        },
      ],
    };
    const elements = elementsImportARelire(contrat, {
      source: {},
      cle: [],
      colonnes: [{ nom: "prix.ht", libelle: "Prix hors taxes", sensible: true }],
      tests: [],
      rejets: [],
    });

    const resultat = appliquerSelectionImport(contrat, elements);

    expect(resultat.colonnes[0]?.libelle).toBe("Prix hors taxes");
    expect(resultat.colonnes[0]?.sensible).toBe(true);
  });
});
