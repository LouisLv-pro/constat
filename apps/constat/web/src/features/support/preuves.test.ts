import { describe, expect, it } from "vitest";

// Spec 29 : le badge de confiance de l'en-tête du support et l'onglet « Preuves ». Logique pure :
// les composants ne font que lier ces fonctions à des éléments.
//
// Forme fixée par ces tests (la spec ne nomme pas les fonctions), module pur
// `features/support/preuves.ts` :
// - `libelleConfiance(fiche)` : le texte du badge, lu dans la fiche de la version affichée
//   (`confiance`, `preuves`, `provenance` ; les trois manquent sur une version d'avant la spec) ;
// - `groupesDePreuves(preuves)` : les preuves d'une fiche rangées par diapositive. Chaque groupe
//   est `{ cle, textes: [{ chemin, champ, nombres: [{ nombre, etat, detail }] }] }`. `cle` vaut
//   `sections[i].diapositives[j]` pour un texte de diapositive, `support` pour les autres
//   (titre, sous-titre, titre de section, conclusion) ; `champ` est le dernier segment du chemin
//   d'un texte de diapositive (le chemin entier sinon) ; `detail` dit la cellule d'un nombre
//   retrouvé (ligne, colonne, analyse), la raison d'un nombre exempté, et reste vide pour un
//   nombre absent. L'ordre est celui des preuves.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Etat = "retrouve" | "exempte" | "absent";

interface Cellule {
  analyse: string;
  colonne: string;
  ligne: number;
  repere: Record<string, string>;
}

interface Nombre {
  nombre: string;
  etat: Etat;
  cellules?: Cellule[];
  plusieurs?: boolean;
  raison?: string;
}

interface PreuveTexte {
  chemin: string;
  nombres: Nombre[];
}

interface FicheConfiance {
  confiance?: "verifie" | "a_verifier" | "non_verifie";
  preuves?: PreuveTexte[];
  provenance?: {
    analyses: { id: string; avertissements: { code: string; texte: string }[] }[];
  };
  reserves?: {
    code: string;
    phrase: string;
    detail: string;
    analyse: string;
    diapositives: { chemin: string; annexe: boolean }[];
    chiffres: string[];
  }[];
}

interface LignePreuve {
  nombre: string;
  etat: Etat;
  detail: string;
}

interface GroupePreuves {
  cle: string;
  textes: { chemin: string; champ: string; nombres: LignePreuve[] }[];
}

interface ModulePreuves {
  libelleConfiance: (fiche: FicheConfiance) => string;
  groupesDePreuves: (preuves: PreuveTexte[]) => GroupePreuves[];
}

const CHEMIN = "./preuves";

/** L'élément d'une liste, ou une erreur claire (l'accès par indice peut rendre `undefined`). */
function en<T>(liste: T[], indice: number): T {
  const element = liste[indice];
  if (element === undefined) throw new Error(`élément ${indice} absent`);
  return element;
}

async function charger(): Promise<ModulePreuves> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModulePreuves>;
  return module as ModulePreuves;
}

const analyse = (id: string, avertissements = 0) => ({
  id,
  avertissements: Array.from({ length: avertissements }, (_, i) => ({
    code: "MOYENNE_SANS_EFFECTIF",
    texte: `avertissement ${i + 1}`,
  })),
});

const reserve = (analyseId: string) => ({
  code: "JOINTURE_DEMULTIPLIE",
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "jointure qui répète",
  analyse: analyseId,
  diapositives: [{ chemin: "sections[0].diapositives[0]", annexe: false }],
  chiffres: [],
});

const absent = (nombre: string): Nombre => ({ nombre, etat: "absent", cellules: [] });

describe("libelleConfiance", () => {
  it("dit « Chiffres vérifiés » avec le nombre d'analyses", async () => {
    const { libelleConfiance } = await charger();

    const fiche: FicheConfiance = {
      confiance: "verifie",
      preuves: [],
      provenance: { analyses: [analyse("a"), analyse("b"), analyse("c")] },
    };

    expect(libelleConfiance(fiche)).toBe("Chiffres vérifiés, 3 analyses");
  });

  it("met l'analyse au singulier quand il n'y en a qu'une", async () => {
    const { libelleConfiance } = await charger();

    const fiche: FicheConfiance = {
      confiance: "verifie",
      preuves: [],
      provenance: { analyses: [analyse("a")] },
    };

    expect(libelleConfiance(fiche)).toBe("Chiffres vérifiés, 1 analyse");
  });

  // Spec 74 : le badge compte les réserves, pas les avertissements des analyses.
  it("dit « À vérifier » avec le total des réserves des analyses", async () => {
    const { libelleConfiance } = await charger();

    const fiche: FicheConfiance = {
      confiance: "a_verifier",
      preuves: [],
      provenance: { analyses: [analyse("a", 1), analyse("b", 1), analyse("c")] },
      reserves: [reserve("a"), reserve("b")],
    };

    expect(libelleConfiance(fiche)).toBe("À vérifier : 2 réserves");
  });

  it("met la réserve au singulier quand il n'y en a qu'une", async () => {
    const { libelleConfiance } = await charger();

    const fiche: FicheConfiance = {
      confiance: "a_verifier",
      preuves: [],
      provenance: { analyses: [analyse("a", 1)] },
      reserves: [reserve("a")],
    };

    expect(libelleConfiance(fiche)).toBe("À vérifier : 1 réserve");
  });

  it("dit encore « À vérifier » quand seul le rendu n'est pas vérifié (aucun avertissement d'analyse)", async () => {
    const { libelleConfiance } = await charger();

    const fiche: FicheConfiance = {
      confiance: "a_verifier",
      preuves: [],
      provenance: { analyses: [analyse("a")] },
    };

    expect(libelleConfiance(fiche).startsWith("À vérifier")).toBe(true);
  });

  it("compte les chiffres absents de tous les textes, pas les exemptés ni les retrouvés", async () => {
    const { libelleConfiance } = await charger();

    const fiche: FicheConfiance = {
      confiance: "non_verifie",
      preuves: [
        {
          chemin: "sections[0].diapositives[0].commentaire",
          nombres: [absent("999 %"), { nombre: "5 %", etat: "retrouve", cellules: [] }],
        },
        {
          chemin: "conclusion[0]",
          nombres: [absent("12"), { nombre: "2026", etat: "exempte", raison: "année" }],
        },
      ],
      provenance: { analyses: [analyse("a")] },
    };

    expect(libelleConfiance(fiche)).toBe("2 chiffres non vérifiés");
  });

  it("met le chiffre au singulier quand il n'y en a qu'un", async () => {
    const { libelleConfiance } = await charger();

    const fiche: FicheConfiance = {
      confiance: "non_verifie",
      preuves: [{ chemin: "conclusion[0]", nombres: [absent("12")] }],
      provenance: { analyses: [analyse("a")] },
    };

    expect(libelleConfiance(fiche)).toBe("1 chiffre non vérifié");
  });

  it("dit « preuves non disponibles pour cette version » pour une version d'avant la spec", async () => {
    const { libelleConfiance } = await charger();

    expect(libelleConfiance({}).toLowerCase()).toContain(
      "preuves non disponibles pour cette version",
    );
  });
});

const PREUVES: PreuveTexte[] = [
  { chemin: "titre", nombres: [{ nombre: "2026", etat: "exempte", raison: "année" }] },
  {
    chemin: "sections[0].diapositives[0].titre",
    nombres: [
      {
        nombre: "12 %",
        etat: "retrouve",
        cellules: [
          {
            analyse: "evolution-par-ville",
            colonne: "evolution_pct",
            ligne: 2,
            repere: { ville: "Lyon" },
          },
        ],
      },
    ],
  },
  {
    chemin: "sections[0].diapositives[1].commentaire",
    nombres: [absent("999"), { nombre: "75", etat: "exempte", raison: "libellé" }],
  },
  { chemin: "conclusion[0]", nombres: [absent("40 %")] },
];

describe("groupesDePreuves", () => {
  it("range les textes par diapositive, les autres sous « support », dans l'ordre", async () => {
    const { groupesDePreuves } = await charger();

    const groupes = groupesDePreuves(PREUVES);

    expect(groupes.map((g) => g.cle)).toEqual([
      "support",
      "sections[0].diapositives[0]",
      "sections[0].diapositives[1]",
    ]);
    expect(en(groupes, 0).textes.map((t) => t.chemin)).toEqual(["titre", "conclusion[0]"]);
    expect(en(groupes, 1).textes.map((t) => t.champ)).toEqual(["titre"]);
    expect(en(groupes, 2).textes.map((t) => t.champ)).toEqual(["commentaire"]);
  });

  it("liste le nombre et la cellule d'un nombre retrouvé : ligne, colonne, analyse", async () => {
    const { groupesDePreuves } = await charger();

    const ligne = en(en(en(groupesDePreuves(PREUVES), 1).textes, 0).nombres, 0);

    expect(ligne.nombre).toBe("12 %");
    expect(ligne.etat).toBe("retrouve");
    expect(ligne.detail).toContain("Lyon");
    expect(ligne.detail).toContain("evolution_pct");
    expect(ligne.detail).toContain("evolution-par-ville");
  });

  it("donne la raison d'un nombre exempté comme détail", async () => {
    const { groupesDePreuves } = await charger();

    const nombres = en(en(groupesDePreuves(PREUVES), 2).textes, 0).nombres;

    expect(nombres.map((n) => [n.nombre, n.etat])).toEqual([
      ["999", "absent"],
      ["75", "exempte"],
    ]);
    expect(en(nombres, 1).detail).toBe("libellé");
  });

  it("laisse sans détail un nombre absent, et ne rend aucun groupe sans preuve", async () => {
    const { groupesDePreuves } = await charger();

    const absents = en(en(groupesDePreuves(PREUVES), 2).textes, 0).nombres;

    expect(en(absents, 0).detail).toBe("");
    expect(groupesDePreuves([])).toEqual([]);
  });
});
