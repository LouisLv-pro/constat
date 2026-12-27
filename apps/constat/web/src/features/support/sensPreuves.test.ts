import { describe, expect, it } from "vitest";

// Spec 31 : les constats de sens s'affichent dans l'onglet « Preuves » (spec 29), sous le texte
// en cause, et comptent dans le badge « À vérifier ». Logique pure de `features/support/preuves.ts`.
//
// Forme imposée à `features/support/preuves.ts` (en compatibilité ascendante avec la spec 29) :
// - `groupesDePreuves(preuves, sens?)` accepte en second argument facultatif la liste des constats
//   de sens `[{ chemin, nature, constat, origine? }]` et attache `sens: ConstatSens[]` sur chaque
//   `TextePreuveGroupe`, y compris pour un texte sans nombre (absent de `preuves`) ;
// - `libelleConfiance(fiche)` compte aussi `fiche.sens?.length` dans le nombre d'avertissements
//   quand `fiche.confiance === "a_verifier"`.
// Chargé par import dynamique pour que `tsc` reste vert en phase rouge.

type NatureSens = "direction" | "superlatif" | "pic" | "cause";

interface ConstatSens {
  chemin: string;
  nature: NatureSens;
  constat: string;
  origine?: "jev";
  classe?: "demontre" | "hypothese" | "contexte" | "consigne";
}

interface PreuveTexte {
  chemin: string;
  nombres: {
    nombre: string;
    etat: "retrouve" | "exempte" | "absent";
    cellules?: {
      analyse: string;
      colonne: string;
      ligne: number;
      repere: Record<string, string>;
    }[];
    raison?: string;
  }[];
}

interface TextePreuveGroupe {
  chemin: string;
  champ: string;
  nombres: { nombre: string; etat: string; detail: string }[];
  sens?: ConstatSens[];
}

interface GroupePreuves {
  cle: string;
  textes: TextePreuveGroupe[];
}

interface FicheConfianceSens {
  confiance?: "verifie" | "a_verifier" | "non_verifie";
  preuves?: PreuveTexte[];
  provenance?: {
    analyses: { id: string; avertissements: { code: string; texte: string }[] }[];
  };
  sens?: ConstatSens[];
}

interface ModulePreuvesSens {
  groupesDePreuves: (preuves: PreuveTexte[], sens?: ConstatSens[]) => GroupePreuves[];
  libelleConfiance: (fiche: FicheConfianceSens) => string;
}

const CHEMIN = "./preuves";

function en<T>(liste: T[], indice: number): T {
  const element = liste[indice];
  if (element === undefined) throw new Error(`élément ${indice} absent`);
  return element;
}

async function charger(): Promise<ModulePreuvesSens> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModulePreuvesSens>;
  return module as ModulePreuvesSens;
}

const CONSTAT_DIRECTION: ConstatSens = {
  chemin: "sections[0].diapositives[0].titre",
  nature: "direction",
  constat: '"progresse" : la série baisse (420 → 388)',
};

const CONSTAT_CAUSE: ConstatSens = {
  chemin: "sections[0].diapositives[0].commentaire",
  nature: "cause",
  constat: 'cause affirmée sans événement du contexte métier : "grâce à"',
};

const CONSTAT_JEV: ConstatSens = {
  chemin: "sections[0].diapositives[0].titre",
  nature: "direction",
  constat: "sens jugé en hausse : la série baisse (420 → 388)",
  origine: "jev",
};

const PREUVE_TITRE: PreuveTexte = {
  chemin: "sections[0].diapositives[0].titre",
  nombres: [
    {
      nombre: "388",
      etat: "retrouve",
      cellules: [{ analyse: "ca-mensuel", colonne: "ca", ligne: 3, repere: { mois: "2026-03" } }],
    },
  ],
};

describe("groupesDePreuves avec constats de sens", () => {
  it("attache un constat de sens sous son texte qui porte déjà des preuves de nombres", async () => {
    // Bug attrapé : le constat de sens est perdu, ou duplique le texte au lieu d'être rattaché
    // sous le même `TextePreuveGroupe`.
    const { groupesDePreuves } = await charger();

    const groupes = groupesDePreuves([PREUVE_TITRE], [CONSTAT_DIRECTION]);

    expect(groupes).toHaveLength(1);
    const groupe = en(groupes, 0);
    expect(groupe.cle).toBe("sections[0].diapositives[0]");
    expect(groupe.textes).toHaveLength(1);
    const texte = en(groupe.textes, 0);
    expect(texte.chemin).toBe(PREUVE_TITRE.chemin);
    expect(texte.nombres).toHaveLength(1);
    expect(texte.sens).toEqual([CONSTAT_DIRECTION]);
  });

  it("crée l'entrée d'un texte sans nombre qui porte un constat de sens, sous sa diapositive", async () => {
    // Bug attrapé : un titre sans chiffre (« Le CA progresse ») est absent de `preuves`, donc
    // son constat de sens n'apparaît jamais dans l'onglet « Preuves ».
    const { groupesDePreuves } = await charger();

    const groupes = groupesDePreuves([], [CONSTAT_DIRECTION, CONSTAT_CAUSE]);

    expect(groupes).toHaveLength(1);
    const groupe = en(groupes, 0);
    expect(groupe.cle).toBe("sections[0].diapositives[0]");
    expect(groupe.textes.map((t) => [t.chemin, t.champ])).toEqual([
      ["sections[0].diapositives[0].titre", "titre"],
      ["sections[0].diapositives[0].commentaire", "commentaire"],
    ]);
    expect(en(groupe.textes, 0).nombres).toEqual([]);
    expect(en(groupe.textes, 0).sens).toEqual([CONSTAT_DIRECTION]);
    expect(en(groupe.textes, 1).sens).toEqual([CONSTAT_CAUSE]);
  });

  it("range un constat de sens du support entier sous « support »", async () => {
    // Bug attrapé : un constat de cause sur la conclusion crée une clé invalide au lieu du groupe
    // `support`.
    const { groupesDePreuves } = await charger();
    const conclusion: ConstatSens = {
      chemin: "conclusion[0]",
      nature: "cause",
      constat: 'cause affirmée sans événement du contexte métier : "suite à"',
    };

    const groupes = groupesDePreuves([], [conclusion]);

    expect(groupes).toHaveLength(1);
    expect(en(groupes, 0).cle).toBe("support");
    expect(en(en(groupes, 0).textes, 0).chemin).toBe("conclusion[0]");
    expect(en(en(groupes, 0).textes, 0).sens).toEqual([conclusion]);
  });

  it("garde plusieurs constats et l'origine « jev » sur le même texte, et laisse sens vide ailleurs", async () => {
    // Bug attrapé : un second constat écrase le premier, ou `origine: "jev"` est perdu.
    const { groupesDePreuves } = await charger();
    const autrePreuve: PreuveTexte = {
      chemin: "sections[0].diapositives[1].titre",
      nombres: [{ nombre: "12 %", etat: "absent", cellules: [] }],
    };

    const groupes = groupesDePreuves([PREUVE_TITRE, autrePreuve], [CONSTAT_DIRECTION, CONSTAT_JEV]);

    expect(en(en(groupes, 0).textes, 0).sens).toEqual([CONSTAT_DIRECTION, CONSTAT_JEV]);
    expect(en(en(groupes, 1).textes, 0).sens).toEqual([]);
  });
});

describe("libelleConfiance avec constats de sens", () => {
  it("compte les constats de sens dans les avertissements au lieu de dire « rendu non vérifié »", async () => {
    // Bug attrapé : quand `confiance` vaut `a_verifier` à cause d'un constat de sens (sans
    // avertissement d'analyse), le badge affiche à tort « À vérifier : rendu non vérifié ».
    const { libelleConfiance } = await charger();

    // Spec 74 : seul un constat démontré compte ; une cause est une hypothèse.
    const direction: ConstatSens = { ...CONSTAT_DIRECTION, classe: "demontre" };
    const cause: ConstatSens = { ...CONSTAT_CAUSE, classe: "hypothese" };
    const un = libelleConfiance({
      confiance: "a_verifier",
      preuves: [],
      provenance: { analyses: [{ id: "ca-mensuel", avertissements: [] }] },
      sens: [direction, cause],
    });
    const deux = libelleConfiance({
      confiance: "a_verifier",
      preuves: [],
      provenance: { analyses: [{ id: "ca-mensuel", avertissements: [] }] },
      sens: [direction, { ...direction, chemin: "conclusion[0]" }],
    });

    expect(un).toBe("À vérifier : 1 réserve");
    expect(deux).toBe("À vérifier : 2 réserves");
  });
});
