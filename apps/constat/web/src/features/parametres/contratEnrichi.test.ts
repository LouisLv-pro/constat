import { describe, expect, it } from "vitest";

// Spec 25 (interface) : pastille « à confirmer » et additivité d'une mesure, en logique pure.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `contratEnrichi.ts` :
// - `champsAConfirmer(contrat)` : les chemins des champs dont l'origine n'est pas `utilisateur`,
//   dans l'ordre : d'abord `cle` (si la clé n'est pas vide), puis, colonne par colonne,
//   `colonnes.<nom>.<champ>` pour chaque champ de `origines`. Une pastille par chemin ;
// - `toutConfirmer(contrat)` : copie du contrat où `origine_cle` et chaque origine valent
//   `utilisateur`, sans toucher aux valeurs (le bouton « Tout confirmer » d'une source ; le
//   serveur fait de même par `confirmer_contrat`) ;
// - `erreurAdditivite(colonne)` : un message si `semi_additive` n'a pas de colonne
//   (`non_additive_sur` vide), sinon `null` ;
// - `enregistrable(contrat)` : faux tant qu'une mesure a une `erreurAdditivite`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Colonne {
  nom: string;
  role: string;
  additivite?: string;
  non_additive_sur?: string;
  origines: Record<string, string>;
}

interface Contrat {
  table: string;
  cle: string[];
  origine_cle: string;
  colonnes: Colonne[];
}

interface ModuleContratEnrichi {
  champsAConfirmer: (contrat: Contrat) => string[];
  toutConfirmer: (contrat: Contrat) => Contrat;
  erreurAdditivite: (colonne: Colonne) => string | null;
  enregistrable: (contrat: Contrat) => boolean;
}

const CHEMIN = "./contratEnrichi";

async function charger(): Promise<ModuleContratEnrichi> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleContratEnrichi>;
  return module as ModuleContratEnrichi;
}

function colonne(c: Contrat, nom: string): Colonne {
  const trouvee = c.colonnes.find((x) => x.nom === nom);
  if (!trouvee) throw new Error(`colonne absente : ${nom}`);
  return trouvee;
}

function contrat(): Contrat {
  return {
    table: "stocks",
    cle: ["date", "entrepot"],
    origine_cle: "regle",
    colonnes: [
      {
        nom: "entrepot",
        role: "dimension",
        origines: { role: "utilisateur", agregation: "regle", sensible: "regle" },
      },
      {
        nom: "stock",
        role: "mesure",
        additivite: "semi_additive",
        non_additive_sur: "date",
        origines: {
          role: "regle",
          agregation: "regle",
          additivite: "regle",
          sensible: "utilisateur",
        },
      },
    ],
  };
}

describe("champsAConfirmer", () => {
  it("marque chaque champ d'origine regle, la clé d'abord, et aucun champ d'origine utilisateur", async () => {
    const { champsAConfirmer } = await charger();

    expect(champsAConfirmer(contrat())).toEqual([
      "cle",
      "colonnes.entrepot.agregation",
      "colonnes.entrepot.sensible",
      "colonnes.stock.role",
      "colonnes.stock.agregation",
      "colonnes.stock.additivite",
    ]);
  });

  it("ne marque pas une clé vide", async () => {
    const { champsAConfirmer } = await charger();
    const sansCle = { ...contrat(), cle: [] };

    expect(champsAConfirmer(sansCle)).not.toContain("cle");
  });

  it("traite jev, assistant et import comme à confirmer (seul utilisateur confirme)", async () => {
    const { champsAConfirmer } = await charger();
    const autre = contrat();
    colonne(autre, "entrepot").origines = {
      role: "jev",
      agregation: "import",
      sensible: "assistant",
    };

    expect(champsAConfirmer(autre)).toEqual(
      expect.arrayContaining([
        "colonnes.entrepot.role",
        "colonnes.entrepot.agregation",
        "colonnes.entrepot.sensible",
      ]),
    );
  });
});

describe("toutConfirmer", () => {
  it("ne laisse aucune pastille, sans changer aucune valeur", async () => {
    const { champsAConfirmer, toutConfirmer } = await charger();
    const avant = contrat();

    const apres = toutConfirmer(avant);

    expect(champsAConfirmer(apres)).toEqual([]);
    expect(apres.origine_cle).toBe("utilisateur");
    expect(apres.cle).toEqual(avant.cle);
    expect(apres.colonnes.map(({ origines: _o, ...valeurs }) => valeurs)).toEqual(
      avant.colonnes.map(({ origines: _o, ...valeurs }) => valeurs),
    );
  });

  it("ne modifie pas le contrat reçu", async () => {
    const { toutConfirmer } = await charger();
    const avant = contrat();

    toutConfirmer(avant);

    expect(avant).toEqual(contrat());
  });
});

describe("additivité d'une mesure", () => {
  it("semi_additive sans colonne est une erreur, avec une colonne non", async () => {
    const { erreurAdditivite } = await charger();
    const stock = colonne(contrat(), "stock");

    expect(erreurAdditivite({ ...stock, non_additive_sur: "" })).toEqual(expect.any(String));
    expect(erreurAdditivite({ ...stock, non_additive_sur: "" })).not.toBe("");
    expect(erreurAdditivite(stock)).toBeNull();
  });

  it("additive et non_additive n'exigent aucune colonne", async () => {
    const { erreurAdditivite } = await charger();
    const stock = colonne(contrat(), "stock");

    expect(erreurAdditivite({ ...stock, additivite: "additive", non_additive_sur: "" })).toBeNull();
    expect(
      erreurAdditivite({ ...stock, additivite: "non_additive", non_additive_sur: "" }),
    ).toBeNull();
  });

  it("l'enregistrement est refusé tant qu'une mesure semi_additive n'a pas de colonne", async () => {
    const { enregistrable } = await charger();
    const incomplet = contrat();
    colonne(incomplet, "stock").non_additive_sur = "";
    const complet = contrat();

    expect(enregistrable(incomplet)).toBe(false);
    expect(enregistrable(complet)).toBe(true);
  });
});
