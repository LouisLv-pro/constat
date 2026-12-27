import { describe, expect, it } from "vitest";

// Spec 09, « Étapes d'outils » : repli des étapes d'un tour fini, motif d'un refus, avertissements
// de la spec 28, boutons d'une étape (spec 29 pour « Voir le résultat » et « Copier en CSV »).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/etapes.ts` :
// - type `EtapeLue` : `{ id, nom, etat, motif?, avertissements? }` ; `nom` : "interroger" |
//   "composer_support" | "memoriser" ; `etat` : "en-cours" | "reussi" | "refuse" ; `motif` : le
//   texte de refus de l'outil ; `avertissements` : lignes d'avertissement de la requête ;
// - `organiserEtapes(etapes, { tourFini, affichage })` rend une liste d'éléments, dans l'ordre :
//   `{ type: "etape", etape }` ou `{ type: "resume", libelle, etapes }` (les étapes repliées,
//   dans leur ordre d'origine). `affichage` : "resumer" (défaut du réglage) ou "tout".
//   Pendant le tour (`tourFini: false`) ou en mode "tout" : une étape par élément, rien de replié ;
// - `motifDeRefus(sortie)` : le texte que l'outil a renvoyé (une chaîne, un message dont
//   `content` est une chaîne ou une liste de blocs `{ type: "text", text }`), sans espaces de
//   bord ; `null` quand il n'y a rien à montrer ;
// - (spec 74) `avertissementsDeSortie` a disparu : les avertissements viennent de `artifact`
//   (voir `etapes74.test.ts`) ;
// - `actionsEtape({ nom, etat, sql? })` : `{ ouvrir, copierSql, voirResultat }`, trois booléens.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface EtapeLue {
  id: string;
  nom: string;
  etat: "en-cours" | "reussi" | "refuse";
  motif?: string | null;
  avertissements?: { code: string; classe: string; phrase: string; detail?: string }[];
}
type Element =
  { type: "etape"; etape: EtapeLue } | { type: "resume"; libelle: string; etapes: EtapeLue[] };
interface ModuleEtapes {
  organiserEtapes: (
    etapes: EtapeLue[],
    options: { tourFini: boolean; affichage: "resumer" | "tout" },
  ) => Element[];
  motifDeRefus: (sortie: unknown) => string | null;
  actionsEtape: (etape: { nom: string; etat: string; sql?: string }) => {
    ouvrir: boolean;
    copierSql: boolean;
    voirResultat: boolean;
  };
}

const CHEMIN = "./etapes";

async function charger(): Promise<ModuleEtapes> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleEtapes;
}

const requete = (id: string, surcharge: Partial<EtapeLue> = {}): EtapeLue => ({
  id,
  nom: "interroger",
  etat: "reussi",
  ...surcharge,
});
const support = (id: string, surcharge: Partial<EtapeLue> = {}): EtapeLue => ({
  id,
  nom: "composer_support",
  etat: "reussi",
  ...surcharge,
});
const FINI = { tourFini: true, affichage: "resumer" as const };

describe("organiserEtapes, tour fini", () => {
  // Bug attrapé : les étapes d'un tour fini noient la réponse (rien n'est replié), ou le résumé
  // compte mal les étapes.
  it("replie quatre requêtes et un support réussis sous leur résumé", async () => {
    const { organiserEtapes } = await charger();
    const etapes = [requete("a"), requete("b"), support("s"), requete("c"), requete("d")];

    const sortie = organiserEtapes(etapes, FINI);

    expect(sortie).toEqual([{ type: "resume", libelle: "4 requêtes, 1 support composé", etapes }]);
  });

  // Bug attrapé : un refus disparaît dans le résumé, l'utilisateur ne voit pas ce qui a échoué.
  it("garde un refus visible, hors du résumé, avec son motif", async () => {
    const { organiserEtapes } = await charger();
    const refus = requete("r", { etat: "refuse", motif: "Table inconnue : ventes_2024." });
    const etapes = [requete("a"), requete("b"), refus, requete("c"), requete("d")];

    const sortie = organiserEtapes(etapes, FINI);

    expect(sortie).toEqual([
      { type: "resume", libelle: "2 requêtes", etapes: [etapes[0], etapes[1]] },
      { type: "etape", etape: refus },
      { type: "resume", libelle: "2 requêtes", etapes: [etapes[3], etapes[4]] },
    ]);
  });

  // Bug attrapé : une réserve (spec 74) est repliée avec les étapes réussies.
  it("garde visible une étape réussie qui porte une réserve", async () => {
    const { organiserEtapes } = await charger();
    const alerte = requete("w", {
      avertissements: [
        {
          code: "JOINTURE_DEMULTIPLIE",
          classe: "demontre",
          phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
          detail: "la jointure répète des lignes de ventes",
        },
      ],
    });
    const etapes = [requete("a"), requete("b"), alerte];

    const sortie = organiserEtapes(etapes, FINI);

    expect(sortie).toEqual([
      { type: "resume", libelle: "2 requêtes", etapes: [etapes[0], etapes[1]] },
      { type: "etape", etape: alerte },
    ]);
  });

  // Bug attrapé : un avertissement vide (`[]`) est pris pour un avertissement.
  it("replie une étape dont la liste d'avertissements est vide", async () => {
    const { organiserEtapes } = await charger();
    const etapes = [requete("a", { avertissements: [] }), requete("b", { avertissements: [] })];

    const sortie = organiserEtapes(etapes, FINI);

    expect(sortie).toEqual([{ type: "resume", libelle: "2 requêtes", etapes }]);
  });

  // Bug attrapé : un seul « support composé » est écrit au pluriel (« 1 supports composés »).
  it("écrit le singulier et le pluriel de chaque compte", async () => {
    const { organiserEtapes } = await charger();

    const [resume] = organiserEtapes([requete("a"), support("s"), support("t")], FINI);

    expect(resume).toMatchObject({ type: "resume", libelle: "1 requête, 2 supports composés" });
  });

  // Bug attrapé : le résumé de quelques étapes oublie une des deux sortes (« 2 supports » sans
  // requête quand il n'y en a pas, ou un « 0 requête »).
  it("n'écrit pas de compte à zéro", async () => {
    const { organiserEtapes } = await charger();

    const [resume] = organiserEtapes([support("s"), support("t")], FINI);

    expect(resume).toMatchObject({ libelle: "2 supports composés" });
  });
});

describe("organiserEtapes, tour en cours ou mode « Tout montrer »", () => {
  // Bug attrapé : les étapes se replient pendant le tour, avant la fin : la liste saute.
  it("n'abrège rien pendant le tour", async () => {
    const { organiserEtapes } = await charger();
    const etapes = [requete("a"), requete("b"), support("s")];

    const sortie = organiserEtapes(etapes, { tourFini: false, affichage: "resumer" });

    expect(sortie).toEqual(etapes.map((etape) => ({ type: "etape", etape })));
  });

  // Bug attrapé : le réglage « Tout montrer » est ignoré.
  it("montre chaque étape en mode « Tout montrer », même tour fini", async () => {
    const { organiserEtapes } = await charger();
    const etapes = [requete("a"), requete("b"), support("s")];

    const sortie = organiserEtapes(etapes, { tourFini: true, affichage: "tout" });

    expect(sortie).toEqual(etapes.map((etape) => ({ type: "etape", etape })));
  });

  // Bug attrapé : une liste vide produit un résumé « 0 requête ».
  it("rend une liste vide pour aucune étape", async () => {
    const { organiserEtapes } = await charger();

    expect(organiserEtapes([], FINI)).toEqual([]);
  });
});

describe("motifDeRefus", () => {
  // Bug attrapé : l'étape dit « refusé » sans raison (état d'avant la spec).
  it("rend le texte renvoyé par l'outil", async () => {
    const { motifDeRefus } = await charger();

    expect(motifDeRefus("  Table inconnue : ventes_2024.\n")).toBe("Table inconnue : ventes_2024.");
  });

  // Bug attrapé : le motif d'un `ToolMessage` n'est pas lu quand la sortie est un message.
  it("lit le contenu d'un message d'outil, en chaîne ou en blocs de texte", async () => {
    const { motifDeRefus } = await charger();

    expect(motifDeRefus({ content: "Refusé : lecture seule." })).toBe("Refusé : lecture seule.");
    expect(
      motifDeRefus({
        content: [
          { type: "text", text: "Refusé :" },
          { type: "text", text: " lecture seule." },
        ],
      }),
    ).toBe("Refusé : lecture seule.");
  });

  // Bug attrapé : une sortie absente ou vide affiche « null » ou « undefined » sous l'étape.
  it("rend null quand il n'y a rien à montrer", async () => {
    const { motifDeRefus } = await charger();

    expect(motifDeRefus(null)).toBeNull();
    expect(motifDeRefus(undefined)).toBeNull();
    expect(motifDeRefus("   ")).toBeNull();
    expect(motifDeRefus({ content: "" })).toBeNull();
  });

  // Bug attrapé : le refus de l'utilisateur sur une carte se lit en anglais, avec l'id de l'appel.
  it("ne garde que la raison d'un refus sur la carte, y compris d'un ancien fil", async () => {
    const { motifDeRefus } = await charger();
    const debut = "User rejected the tool call for `enregistrer` with";

    expect(motifDeRefus(`${debut} reason: Refusé par l'utilisateur.\nRien n'est écrit.`)).toBe(
      "Refusé par l'utilisateur.\nRien n'est écrit.",
    );
    expect(
      motifDeRefus(
        `${debut} id appel_1. The tool was not executed. Do not retry this tool call unless the user explicitly requests it.`,
      ),
    ).toBe("Refusé par l'utilisateur.");
  });
});

describe("actionsEtape", () => {
  // Bug attrapé : « Ouvrir » absent pour un support composé, ou proposé pour une requête.
  it("propose « Ouvrir » pour un support réussi seulement", async () => {
    const { actionsEtape } = await charger();

    expect(actionsEtape({ nom: "composer_support", etat: "reussi" }).ouvrir).toBe(true);
    expect(actionsEtape({ nom: "composer_support", etat: "refuse" }).ouvrir).toBe(false);
    expect(actionsEtape({ nom: "composer_support", etat: "en-cours" }).ouvrir).toBe(false);
    expect(actionsEtape({ nom: "interroger", etat: "reussi", sql: "SELECT 1" }).ouvrir).toBe(false);
  });

  // Bug attrapé : « Copier » proposé sans SQL (copie du vide), ou jamais proposé.
  it("propose « Copier » quand la requête a un SQL", async () => {
    const { actionsEtape } = await charger();

    expect(actionsEtape({ nom: "interroger", etat: "reussi", sql: "SELECT 1" }).copierSql).toBe(
      true,
    );
    expect(actionsEtape({ nom: "interroger", etat: "reussi", sql: "" }).copierSql).toBe(false);
    expect(actionsEtape({ nom: "interroger", etat: "reussi" }).copierSql).toBe(false);
  });

  // Bug attrapé : « Voir le résultat » (spec 29) proposé pour un refus, qui n'a pas de résultat.
  it("propose « Voir le résultat » pour une requête réussie seulement", async () => {
    const { actionsEtape } = await charger();

    expect(actionsEtape({ nom: "interroger", etat: "reussi", sql: "SELECT 1" }).voirResultat).toBe(
      true,
    );
    expect(actionsEtape({ nom: "interroger", etat: "refuse", sql: "SELECT 1" }).voirResultat).toBe(
      false,
    );
    expect(actionsEtape({ nom: "composer_support", etat: "reussi" }).voirResultat).toBe(false);
  });
});
