import { describe, expect, it, vi } from "vitest";

// Spec 27 (interface) : le compte rendu d'un dépôt et le choix des tests proposés, en logique pure.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `qualite.ts` :
// - `lignesCompteRendu(compteRendu, tests)` : les lignes du compte rendu, la dérive d'abord, puis
//   les tests (leurs résultats, puis les tests retirés). Une ligne : `{ genre: "derive" | "test",
//   texte, bloquantEnEchec }`. Un constat de dérive donne son `detail` ; un résultat de test son
//   `constate` ; un test retiré sa `raison`. `bloquantEnEchec` est vrai pour un résultat d'état
//   `echec` dont le test (retrouvé par `id` dans `tests`, la liste des tests du contrat) est
//   `bloquant`, faux partout ailleurs. Une étape `non_faite` donne une seule ligne de son genre
//   dont le texte contient « non fait ».
// - `contratAvecTestsCoches(contrat, proposes, coches)` : copie du contrat dont `tests` garde les
//   tests déjà déclarés puis ajoute les tests proposés dont l'indice est dans `coches`, dans
//   l'ordre de la proposition (pas celui des clics). Le contrat reçu n'est pas modifié ; les tests
//   ajoutés n'ont pas d'`id` (c'est le code qui le donne).
// - `enregistrerTestsCoches(contrat, proposes, coches, definirContrat)` : appelle une seule fois
//   `definirContrat(contratAvecTestsCoches(...))` et rend sa promesse ; sans test coché, n'appelle
//   rien (rien à enregistrer).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Constat {
  type: string;
  colonne: string | null;
  avant: unknown;
  apres: unknown;
  detail: string;
}

interface ResultatTest {
  id: number;
  etat: "ok" | "echec" | "erreur";
  constate: string;
}

interface TestContrat {
  id?: number;
  type: string;
  severite: "bloquant" | "avertissement";
  [champ: string]: unknown;
}

interface CompteRendu {
  derive:
    | { etat: "faite"; constats: Constat[] }
    | { etat: "non_faite" }
    | { etat: "erreur"; constats?: Constat[] };
  qualite:
    | {
        etat: "faite";
        resultats: ResultatTest[];
        retires: { id: number; type: string; raison: string }[];
      }
    | { etat: "non_faite" }
    | { etat: "erreur" };
}

interface Ligne {
  genre: "derive" | "test";
  texte: string;
  bloquantEnEchec: boolean;
}

interface ContratAvecTests {
  table: string;
  titre: string;
  tests: TestContrat[];
}

interface ModuleQualite {
  lignesCompteRendu: (compteRendu: CompteRendu, tests: TestContrat[]) => Ligne[];
  contratAvecTestsCoches: (
    contrat: ContratAvecTests,
    proposes: TestContrat[],
    coches: readonly number[],
  ) => ContratAvecTests;
  enregistrerTestsCoches: (
    contrat: ContratAvecTests,
    proposes: TestContrat[],
    coches: readonly number[],
    definirContrat: (contrat: ContratAvecTests) => Promise<unknown>,
  ) => Promise<unknown>;
}

const CHEMIN = "./qualite";

async function charger(): Promise<ModuleQualite> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleQualite>;
  return module as ModuleQualite;
}

const TESTS: TestContrat[] = [
  { id: 1, type: "unique", colonnes: ["id"], severite: "bloquant" },
  { id: 2, type: "lignes_min", minimum: 100, severite: "avertissement" },
  { id: 3, type: "non_nul", colonne: "ville", severite: "bloquant" },
];

const COMPTE_RENDU: CompteRendu = {
  derive: {
    etat: "faite",
    constats: [
      {
        type: "lignes",
        colonne: null,
        avant: 100,
        apres: 1340,
        detail: "1 240 lignes de plus",
      },
      {
        type: "modalites_nouvelles",
        colonne: "ville",
        avant: null,
        apres: 2,
        detail: "2 nouvelles valeurs dans ville (Brest, Pau)",
      },
    ],
  },
  qualite: {
    etat: "faite",
    resultats: [
      { id: 1, etat: "echec", constate: "14 combinaisons en double" },
      { id: 2, etat: "echec", constate: "1340 lignes, 100 attendues au moins" },
      { id: 3, etat: "ok", constate: "aucune valeur manquante" },
    ],
    retires: [{ id: 9, type: "plage", raison: "colonne `ca` disparue" }],
  },
};

describe("compte rendu d'un dépôt", () => {
  it("liste la dérive d'abord, puis les tests, puis les tests retirés", async () => {
    // Bug attrapé : tests avant la dérive, ou une ligne perdue (les retirés oubliés).
    const { lignesCompteRendu } = await charger();

    const lignes = lignesCompteRendu(COMPTE_RENDU, TESTS);

    expect(lignes.map((l) => [l.genre, l.texte])).toEqual([
      ["derive", "1 240 lignes de plus"],
      ["derive", "2 nouvelles valeurs dans ville (Brest, Pau)"],
      ["test", "14 combinaisons en double"],
      ["test", "1340 lignes, 100 attendues au moins"],
      ["test", "aucune valeur manquante"],
      ["test", "colonne `ca` disparue"],
    ]);
  });

  it("marque un test bloquant en échec, et lui seul", async () => {
    // Bug attrapé : un avertissement en échec marqué comme bloquant (alarme permanente), un test
    // qui réussit marqué, ou la sévérité cherchée à la mauvaise position (id pris pour un indice).
    const { lignesCompteRendu } = await charger();

    const lignes = lignesCompteRendu(COMPTE_RENDU, TESTS);

    const tests = lignes.filter((l) => l.genre === "test");
    expect(tests.map((l) => l.bloquantEnEchec)).toEqual([true, false, false, false]);
    expect(lignes.filter((l) => l.genre === "derive").every((l) => !l.bloquantEnEchec)).toBe(true);
  });

  it("retrouve la sévérité par l'id du test, pas par sa position", async () => {
    // Bug attrapé : résultats et tests supposés dans le même ordre (le contrat est réordonné).
    const { lignesCompteRendu } = await charger();
    const inverses = [...TESTS].reverse();

    const lignes = lignesCompteRendu(COMPTE_RENDU, inverses);

    const tests = lignes.filter((l) => l.genre === "test");
    expect(tests.map((l) => l.bloquantEnEchec)).toEqual([true, false, false, false]);
  });

  it("dit « non fait » pour une étape non faite, une seule ligne par étape", async () => {
    // Bug attrapé : une étape non faite n'apparaît pas (l'utilisateur croit que tout va bien) ou
    // lève une erreur faute de `constats` / `resultats`.
    const { lignesCompteRendu } = await charger();

    const lignes = lignesCompteRendu(
      { derive: { etat: "non_faite" }, qualite: { etat: "non_faite" } },
      TESTS,
    );

    expect(lignes.map((l) => l.genre)).toEqual(["derive", "test"]);
    for (const ligne of lignes) {
      expect(ligne.texte).toContain("non fait");
      expect(ligne.bloquantEnEchec).toBe(false);
    }
  });

  it("ne rend aucune ligne pour un premier dépôt sans test", async () => {
    // Bug attrapé : une ligne « aucune dérive » ou « 0 test » écrite à chaque premier dépôt.
    const { lignesCompteRendu } = await charger();

    const lignes = lignesCompteRendu(
      {
        derive: { etat: "faite", constats: [] },
        qualite: { etat: "faite", resultats: [], retires: [] },
      },
      [],
    );

    expect(lignes).toEqual([]);
  });
});

describe("tests proposés", () => {
  const DECLARE = TESTS[0] as TestContrat;
  const CONTRAT: ContratAvecTests = { table: "ventes", titre: "Ventes", tests: [DECLARE] };
  const PROPOSES: TestContrat[] = [
    { type: "non_nul", colonne: "date", severite: "bloquant" },
    {
      type: "valeurs_admises",
      colonne: "ville",
      valeurs: ["Lyon", "Paris"],
      severite: "avertissement",
    },
    { type: "non_nul", colonne: "ville", severite: "bloquant" },
  ];

  it("envoie à definir_contrat les tests déjà déclarés et les deux tests cochés", async () => {
    // Bug attrapé : les tests déjà déclarés sont écrasés par les cochés, ou un test non coché part
    // aussi.
    const { enregistrerTestsCoches } = await charger();
    const definir = vi.fn(() => Promise.resolve({ ok: true }));

    await enregistrerTestsCoches(CONTRAT, PROPOSES, [2, 0], definir);

    expect(definir).toHaveBeenCalledTimes(1);
    const appels = definir.mock.calls as unknown as ContratAvecTests[][];
    const envoye = appels[0]?.[0];
    expect(envoye?.tests).toEqual([DECLARE, PROPOSES[0], PROPOSES[2]]);
    expect(envoye?.table).toBe("ventes");
    expect(envoye?.titre).toBe("Ventes");
  });

  it("n'ajoute aucun id aux tests cochés et laisse le contrat reçu intact", async () => {
    // Bug attrapé : un id inventé par l'interface (collision avec ceux du code), ou le contrat de
    // l'écran muté en place avant même la réponse du serveur.
    const { contratAvecTestsCoches } = await charger();
    const avant = structuredClone(CONTRAT);

    const nouveau = contratAvecTestsCoches(CONTRAT, PROPOSES, [1]);

    expect(nouveau.tests).toHaveLength(2);
    expect(nouveau.tests[1]).toEqual(PROPOSES[1]);
    expect(nouveau.tests[1] && "id" in nouveau.tests[1]).toBe(false);
    expect(CONTRAT).toEqual(avant);
    expect(nouveau).not.toBe(CONTRAT);
  });

  it("n'appelle rien quand aucun test n'est coché", async () => {
    // Bug attrapé : un enregistrement vide qui relance le contrôle pour rien.
    const { enregistrerTestsCoches } = await charger();
    const definir = vi.fn(() => Promise.resolve({ ok: true }));

    await enregistrerTestsCoches(CONTRAT, PROPOSES, [], definir);

    expect(definir).not.toHaveBeenCalled();
  });

  it("ignore un indice coché qui ne désigne aucune proposition", async () => {
    // Bug attrapé : `undefined` envoyé dans `tests` (le serveur refuse tout le contrat).
    const { contratAvecTestsCoches } = await charger();

    const nouveau = contratAvecTestsCoches(CONTRAT, PROPOSES, [0, 7]);

    expect(nouveau.tests).toEqual([DECLARE, PROPOSES[0]]);
  });
});
