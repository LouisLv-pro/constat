import { describe, expect, it } from "vitest";

// Spec 47, « Versions lisibles » : libellé du sélecteur, entrées du menu des versions, et
// avertissements / textes non vérifiés toujours lus sur la version regardée (pas la dernière).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/support/versions.ts` :
// - `libelleOrigineVersion(origine)` : `"composition"` -> `"composition"`, `"rejeu"` -> `"rejeu"`,
//   `"edition"` -> `"édition"`, `"restauration"` -> `"restauration"`, absente -> `""` ;
// - `libelleVersion(fiche)` : `"v<n> · <origine> · <date courte>"`, ex. `"v3 · édition · 14 nov."`.
//   Omet proprement tout morceau absent ou une date illisible (aucun séparateur orphelin) ;
// - `entreeMenuVersion(fiche)` : `{ version, libelle, origine, date, confiance, nbAvertissements }`
//   où `confiance` est le libellé de confiance (spec 29) et `nbAvertissements` le total des
//   avertissements de la version (fiche + analyses de `provenance`) ;
// - `alertesVersion(fiches, versionRegardee)` : `{ avertissements, nonVerifies }` lus sur la fiche
//   de `versionRegardee`, jamais sur la dernière version. Sans fiche trouvée : liste vide et `null`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type OrigineVersion = "composition" | "rejeu" | "edition" | "restauration";
type ConfianceSupport = "verifie" | "a_verifier" | "non_verifie";

interface FicheVersion {
  support: string;
  version: number;
  titre: string;
  diapositives: number;
  avertissements: string[];
  origine?: OrigineVersion;
  publie_le?: string;
  confiance?: ConfianceSupport;
  textes_non_verifies?: { chemin: string; nombres: (string | number)[] }[];
  provenance?: {
    analyses: { id: string; avertissements: { code: string; texte: string }[] }[];
  };
  reserves?: (typeof RESERVE_TEST)[];
}

const RESERVE_TEST = {
  code: "JOINTURE_DEMULTIPLIE",
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "la jointure répète des lignes",
  analyse: "ca-moyen",
  diapositives: [{ chemin: "sections[0].diapositives[0]", annexe: false }],
  chiffres: ["420"],
};

interface EntreeMenuVersion {
  version: number;
  libelle: string;
  origine: string;
  date: string;
  confiance: string;
  nbAvertissements: number;
}

interface AlertesVersion {
  reserves: (typeof RESERVE_TEST)[];
  sens: unknown[];
  eclairages: unknown[];
  nonVerifies: string | null;
}

interface ModuleVersions {
  libelleOrigineVersion: (origine?: OrigineVersion | null) => string;
  libelleVersion: (fiche: Pick<FicheVersion, "version" | "origine" | "publie_le">) => string;
  entreeMenuVersion: (fiche: FicheVersion) => EntreeMenuVersion;
  alertesVersion: (fiches: readonly FicheVersion[], versionRegardee: number) => AlertesVersion;
}

const CHEMIN = "./versions";

async function charger(): Promise<ModuleVersions> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleVersions;
}

function fiche(surcharge: Partial<FicheVersion> = {}): FicheVersion {
  return {
    support: "bilan-des-ventes",
    version: 1,
    titre: "Bilan des ventes",
    diapositives: 4,
    avertissements: [],
    origine: "composition",
    publie_le: "2026-11-14T12:00:00+00:00",
    confiance: "verifie",
    provenance: { analyses: [{ id: "ca-par-ville", avertissements: [] }] },
    ...surcharge,
  };
}

describe("libelleVersion", () => {
  // Bug attrapé : le sélecteur affiche « Version 3 » ou oublie l'accent sur « édition » ou le
  // format court de la date.
  it("affiche « v3 · édition · 14 nov. » pour une édition du 14 novembre", async () => {
    const { libelleVersion } = await charger();

    expect(
      libelleVersion({
        version: 3,
        origine: "edition",
        publie_le: "2026-11-14T12:00:00+00:00",
      }),
    ).toBe("v3 · édition · 14 nov.");
  });

  // Bug attrapé : une des quatre origines de la spec n'est pas traduite ou tombe dans le vide.
  it.each<[OrigineVersion, string]>([
    ["composition", "v1 · composition · 14 nov."],
    ["rejeu", "v2 · rejeu · 14 nov."],
    ["edition", "v3 · édition · 14 nov."],
    ["restauration", "v4 · restauration · 14 nov."],
  ])("met en forme l'origine %s", async (origine, attendu) => {
    const { libelleVersion } = await charger();
    const version = Number(attendu.slice(1, 2));

    expect(libelleVersion({ version, origine, publie_le: "2026-11-14T12:00:00+00:00" })).toBe(
      attendu,
    );
  });

  // Bug attrapé : une ancienne version sans `origine` ni `publie_le` affiche « v1 ·  · Invalid Date ».
  it("omet proprement origine ou date quand elles manquent ou sont illisibles", async () => {
    const { libelleVersion } = await charger();

    expect(libelleVersion({ version: 1 })).toBe("v1");
    expect(libelleVersion({ version: 2, origine: "rejeu" })).toBe("v2 · rejeu");
    expect(libelleVersion({ version: 2, publie_le: "2026-11-14T12:00:00+00:00" })).toBe(
      "v2 · 14 nov.",
    );
    expect(libelleVersion({ version: 2, origine: "edition", publie_le: "pas-une-date" })).toBe(
      "v2 · édition",
    );
  });
});

describe("entreeMenuVersion", () => {
  // Bug attrapé : le menu omet le niveau de confiance ou ne compte pas les réserves (spec 74 :
  // ni les consignes de la fiche ni les hypothèses des analyses).
  it("rassemble origine, date, confiance et total des réserves de la version", async () => {
    const { entreeMenuVersion } = await charger();

    const entree = entreeMenuVersion(
      fiche({
        version: 3,
        origine: "edition",
        publie_le: "2026-11-14T12:00:00+00:00",
        confiance: "a_verifier",
        avertissements: ["Rendu non vérifié"],
        provenance: {
          analyses: [
            {
              id: "ca-moyen",
              avertissements: [
                { code: "MOYENNE_SANS_EFFECTIF", texte: "moyenne sans effectif" },
                { code: "PETIT_EFFECTIF", texte: "petit effectif" },
              ],
            },
          ],
        },
        reserves: [RESERVE_TEST],
      }),
    );

    expect(entree.version).toBe(3);
    expect(entree.libelle).toBe("v3 · édition · 14 nov.");
    expect(entree.origine).toBe("édition");
    expect(entree.date).toBe("14 nov.");
    expect(entree.confiance).toContain("À vérifier");
    expect(entree.nbAvertissements).toBe(1);
  });

  // Bug attrapé : une version d'avant la spec 29 fait lever le menu au lieu d'indiquer que les
  // preuves ne sont pas disponibles.
  it("tolère une ancienne version sans confiance ni provenance", async () => {
    const { entreeMenuVersion } = await charger();

    const entree = entreeMenuVersion({
      support: "ancien",
      version: 1,
      titre: "Ancien",
      diapositives: 2,
      avertissements: [],
    });

    expect(entree.libelle).toBe("v1");
    expect(entree.origine).toBe("");
    expect(entree.date).toBe("");
    expect(entree.confiance.toLowerCase()).toContain("preuves non disponibles");
    expect(entree.nbAvertissements).toBe(0);
  });
});

describe("alertesVersion", () => {
  const v1 = fiche({
    version: 1,
    origine: "composition",
    avertissements: ["Avertissement de v1"],
    textes_non_verifies: [],
    reserves: [RESERVE_TEST],
  });
  const v2 = fiche({
    version: 2,
    origine: "edition",
    avertissements: [],
    confiance: "non_verifie",
    textes_non_verifies: [{ chemin: "conclusion[0]", nombres: ["999", "888"] }],
  });
  const v3 = fiche({
    version: 3,
    origine: "rejeu",
    avertissements: ["Avertissement de v3"],
    provenance: {
      analyses: [
        {
          id: "ca-moyen",
          avertissements: [{ code: "MOYENNE_SANS_EFFECTIF", texte: "moyenne sans effectif" }],
        },
      ],
    },
  });

  // Bug attrapé : le panneau affiche toujours les réserves de la dernière version lorsqu'on
  // remonte sur v1 ou v2 (spec 74 : réserves et éclairages, plus `fiche.avertissements`).
  it("rend les réserves et textes non vérifiés de la version regardée, pas de la dernière", async () => {
    const { alertesVersion } = await charger();
    const historique = [v1, v2, v3];

    const surV1 = alertesVersion(historique, 1);
    expect(surV1.reserves).toEqual([RESERVE_TEST]);
    expect(surV1.nonVerifies).toBeNull();

    const surV2 = alertesVersion(historique, 2);
    expect(surV2.reserves).toEqual([]);
    expect(surV2.nonVerifies).toBe("2 chiffres non vérifiés");

    const surV3 = alertesVersion(historique, 3);
    expect(surV3.reserves).toEqual([]);
    expect(surV3.nonVerifies).toBeNull();
  });

  // Bug attrapé : une version introuvable retombe silencieusement sur la dernière version et
  // mélange ses alertes.
  it("rend vide quand la version regardée est absente de l'historique", async () => {
    const { alertesVersion } = await charger();

    expect(alertesVersion([v1, v2], 9)).toEqual({
      reserves: [],
      sens: [],
      eclairages: [],
      nonVerifies: null,
    });
  });
});
