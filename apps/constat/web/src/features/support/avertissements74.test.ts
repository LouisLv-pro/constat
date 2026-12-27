import { describe, expect, it } from "vitest";

// Spec 74, « Support (specs 29, 47, 55) » : le badge et le menu des versions comptent les réserves
// (réserves des analyses citées et constats de sens `demontre`), jamais les consignes au modèle
// (`fiche.avertissements`) ni les hypothèses.
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - fiche lue (`lire_preuves`, `fiche_lisible`) : `reserves` (`{code, phrase, detail, analyse,
//   diapositives: [{chemin, annexe}], chiffres}`), `eclairages` (`{code, phrase, detail?,
//   analyse?}`), `classe` sur chaque avertissement de `provenance.analyses` et constat de `sens` ;
// - `libelleConfiance(fiche)` (`preuves.ts`) : « À vérifier : N réserve(s) », « À vérifier » sans
//   compte quand N vaut 0 ;
// - `alertesVersion(fiches, version)` (`versions.ts`) : réserves et éclairages de la version
//   regardée (noms des champs libres), `nonVerifies` inchangé ;
// - `entreeMenuVersion(fiche)` : le compte des réserves, sous `nbReserves` (ou `nbAvertissements`
//   s'il garde son nom).
// Chargé à l'exécution : tant que la forme manque, chaque test échoue, pas la compilation.

type Classe = "demontre" | "hypothese" | "contexte" | "consigne";
interface Reserve {
  code: string;
  phrase: string;
  detail: string;
  analyse: string;
  diapositives: { chemin: string; annexe: boolean }[];
  chiffres: string[];
}
interface Eclairage {
  code: string;
  phrase: string;
  detail?: string;
  analyse?: string;
}
interface Fiche {
  support: string;
  version: number;
  titre: string;
  diapositives: number;
  avertissements: string[];
  confiance?: "verifie" | "verifie_avec_citations" | "a_verifier" | "non_verifie";
  textes_non_verifies?: { chemin: string; nombres: (string | number)[] }[];
  provenance?: {
    analyses: { id: string; avertissements: { code: string; texte: string; classe?: Classe }[] }[];
  };
  sens?: { chemin: string; nature: string; constat: string; origine?: "jev"; classe?: Classe }[];
  reserves?: Reserve[];
  eclairages?: Eclairage[];
}
interface ModulePreuves {
  libelleConfiance: (fiche: Fiche) => string;
}
interface ModuleVersions {
  alertesVersion: (fiches: readonly Fiche[], version: number) => Record<string, unknown>;
  entreeMenuVersion: (fiche: Fiche) => Record<string, unknown>;
}

const PREUVES = "./preuves";
const VERSIONS = "./versions";
const chargerPreuves = async () => (await import(/* @vite-ignore */ PREUVES)) as ModulePreuves;
const chargerVersions = async () => (await import(/* @vite-ignore */ VERSIONS)) as ModuleVersions;

const RE_CODE = /[A-Z]+_[A-Z_]+/;
const CONSIGNE = "TITRE_SUJET : sections[0].diapositives[0].titre : écris un message, pas un sujet";
const RESERVE: Reserve = {
  code: "JOINTURE_DEMULTIPLIE",
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "la jointure ventes.id = livraisons.vente_id répète des lignes de ventes",
  analyse: "ca-joint",
  diapositives: [{ chemin: "sections[0].diapositives[0]", annexe: false }],
  chiffres: ["420"],
};
const ECLAIRAGE: Eclairage = {
  code: "SAISONNALITE",
  phrase: "Même mois de l'an passé, pour comparer.",
  detail: "mars 2025 : 400",
  analyse: "ca-mensuel",
};
const HYPOTHESE_TEXTE = "ca_moyen : moyenne sans effectif";
const DIRECTION = {
  chemin: "sections[0].diapositives[1].titre",
  nature: "direction",
  constat: "« progresse » alors que la série baisse",
  classe: "demontre" as const,
};
const CAUSE = {
  chemin: "sections[0].diapositives[0].commentaire",
  nature: "cause",
  constat: "« grâce à » sans événement au journal",
  classe: "hypothese" as const,
};

const fiche = (surcharge: Partial<Fiche> = {}): Fiche => ({
  support: "bilan",
  version: 1,
  titre: "Bilan",
  diapositives: 2,
  avertissements: [CONSIGNE],
  confiance: "a_verifier",
  provenance: {
    analyses: [
      {
        id: "ca-joint",
        avertissements: [
          { code: "JOINTURE_DEMULTIPLIE", texte: RESERVE.detail, classe: "demontre" },
          { code: "MOYENNE_SANS_EFFECTIF", texte: HYPOTHESE_TEXTE, classe: "hypothese" },
        ],
      },
    ],
  },
  sens: [DIRECTION, CAUSE],
  reserves: [RESERVE],
  eclairages: [ECLAIRAGE],
  ...surcharge,
});

describe("libelleConfiance", () => {
  // Bug attrapé : le badge compte les consignes, les hypothèses ou la cause (« À vérifier : 5 »)
  // au lieu des seules réserves démontrées.
  it("compte les réserves et les constats de sens démontrés", async () => {
    const { libelleConfiance } = await chargerPreuves();

    expect(libelleConfiance(fiche())).toBe("À vérifier : 2 réserves");
  });

  // Bug attrapé : accord du pluriel faux (« 1 réserves »).
  it("met la réserve au singulier", async () => {
    const { libelleConfiance } = await chargerPreuves();

    expect(libelleConfiance(fiche({ sens: [CAUSE] }))).toBe("À vérifier : 1 réserve");
  });

  // Bug attrapé : « À vérifier : 0 réserve » pour une version publiée avant la spec, dont la
  // confiance vient de l'ancienne règle et qui n'a aucune réserve.
  it("dit « À vérifier » sans compte quand aucune réserve n'est lue", async () => {
    const { libelleConfiance } = await chargerPreuves();

    expect(libelleConfiance(fiche({ reserves: [], sens: [CAUSE] }))).toBe("À vérifier");
  });
});

describe("versions", () => {
  // Bug attrapé : les consignes au modèle (`fiche.avertissements`, codes compris) ou les hypothèses
  // des analyses s'affichent sous le menu des versions.
  it("alertesVersion rend réserves et éclairages, sans fiche.avertissements ni hypothèse", async () => {
    const { alertesVersion } = await chargerVersions();
    const fiches = [fiche(), fiche({ version: 2, reserves: [], eclairages: [] })];

    const alertes = alertesVersion(fiches, 1);
    const rendu = JSON.stringify(alertes);

    expect(rendu).toContain(RESERVE.phrase);
    expect(rendu).toContain(ECLAIRAGE.phrase);
    expect(rendu).not.toContain("TITRE_SUJET");
    expect(rendu).not.toContain("écris un message");
    expect(rendu).not.toContain(HYPOTHESE_TEXTE);
    expect(alertes.nonVerifies).toBeNull();
  });

  // Bug attrapé : la version regardée prend les réserves de la dernière.
  it("alertesVersion lit la version regardée, pas la dernière", async () => {
    const { alertesVersion } = await chargerVersions();
    const fiches = [fiche({ reserves: [], eclairages: [] }), fiche({ version: 2 })];

    expect(JSON.stringify(alertesVersion(fiches, 1))).not.toContain(RESERVE.phrase);
    expect(JSON.stringify(alertesVersion(fiches, 2))).toContain(RESERVE.phrase);
  });

  // Bug attrapé : le menu des versions compte consignes et hypothèses (« 4 avertissements »).
  it("entreeMenuVersion compte les réserves", async () => {
    const { entreeMenuVersion } = await chargerVersions();

    const entree = entreeMenuVersion(fiche());

    expect(entree.nbReserves ?? entree.nbAvertissements).toBe(2);
    expect(entree.confiance).toBe("À vérifier : 2 réserves");
    expect(String(entree.confiance)).not.toMatch(RE_CODE);
  });
});
