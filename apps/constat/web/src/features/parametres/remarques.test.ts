import { describe, expect, it } from "vitest";

// Spec 39 : le volet « Ce que le code a remarqué » (rubrique Données, une source à la fois) liste
// les colonnes constantes ou vides, les lignes en double, les dépendances et les colonnes dérivées ;
// chaque ligne a un bouton « Ignorer » qui la retire.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `remarques.ts` :
// - `remarquesDeSource(profil)` : la liste des constats d'un profil de source, chacun
//   `{ id, genre, texte }`. `id` est stable et unique dans la liste. `genre` vaut `constante`,
//   `vide`, `quasi_unique`, `doublons`, `dependance` ou `derivee`. `texte` nomme les colonnes
//   concernées (et la formule pour une dérivée). Un profil d'avant la spec (sans les champs
//   nouveaux) donne une liste vide.
// - `ignorer(remarques, id)` : la liste sans le constat `id`, les autres inchangés et dans le même
//   ordre ; un `id` inconnu rend la liste telle quelle.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Remarque {
  id: string;
  genre: string;
  texte: string;
}

interface ProfilInference {
  table: string;
  lignes: number;
  colonnes: { nom: string; type: string; alertes?: string[]; type_semantique?: string | null }[];
  lignes_en_double?: number;
  dependances?: { de: string; vers: string }[];
  derivees?: { colonne: string; formule: string }[];
}

interface ModuleRemarques {
  remarquesDeSource: (profil: ProfilInference) => Remarque[];
  ignorer: (remarques: Remarque[], id: string) => Remarque[];
}

const CHEMIN = "./remarques";

async function charger(): Promise<ModuleRemarques> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleRemarques>;
  return module as ModuleRemarques;
}

const PROFIL: ProfilInference = {
  table: "commandes",
  lignes: 12,
  colonnes: [
    { nom: "statut", type: "texte", alertes: ["constante"], type_semantique: null },
    { nom: "notes", type: "texte", alertes: ["vide"], type_semantique: null },
    { nom: "libre", type: "texte", alertes: ["quasi_unique"], type_semantique: null },
    { nom: "ville", type: "texte", alertes: [], type_semantique: null },
  ],
  lignes_en_double: 3,
  dependances: [{ de: "ville", vers: "region" }],
  derivees: [{ colonne: "total", formule: "total = prix * quantite" }],
};

describe("volet « Ce que le code a remarqué »", () => {
  it("liste un constat par alerte, par dépendance, par dérivée et pour les lignes en double", async () => {
    // Bug attrapé : un genre de constat oublié dans le volet.
    const { remarquesDeSource } = await charger();

    const remarques = remarquesDeSource(PROFIL);

    expect(remarques.map((r) => r.genre).sort()).toEqual(
      ["constante", "vide", "quasi_unique", "doublons", "dependance", "derivee"].sort(),
    );
  });

  it("nomme les colonnes concernées, et la formule d'une colonne dérivée", async () => {
    // Bug attrapé : une ligne « colonne constante » sans dire laquelle.
    const { remarquesDeSource } = await charger();

    const parGenre = (genre: string) =>
      remarquesDeSource(PROFIL).find((r) => r.genre === genre)?.texte ?? "";

    expect(parGenre("constante")).toContain("statut");
    expect(parGenre("vide")).toContain("notes");
    expect(parGenre("quasi_unique")).toContain("libre");
    expect(parGenre("dependance")).toContain("ville");
    expect(parGenre("dependance")).toContain("region");
    expect(parGenre("derivee")).toContain("total = prix * quantite");
    expect(parGenre("doublons")).toContain("3");
  });

  it("donne à chaque constat un identifiant distinct", async () => {
    // Bug attrapé : deux constats de même identifiant, « Ignorer » en retire deux.
    const { remarquesDeSource } = await charger();

    const ids = remarquesDeSource(PROFIL).map((r) => r.id);

    expect(new Set(ids).size).toBe(ids.length);
  });

  it("n'affiche rien pour une colonne sans alerte, des lignes sans doublon, aucune dépendance", async () => {
    // Bug attrapé : un volet rempli de lignes « 0 ligne en double » ou de colonnes sans alerte.
    const { remarquesDeSource } = await charger();

    const remarques = remarquesDeSource({
      table: "t",
      lignes: 2,
      colonnes: [{ nom: "ville", type: "texte", alertes: [], type_semantique: null }],
      lignes_en_double: 0,
      dependances: [],
      derivees: [],
    });

    expect(remarques).toEqual([]);
  });

  it("lit sans erreur un profil d'avant la spec, sans les champs nouveaux", async () => {
    // Bug attrapé : `undefined.length` sur un profil écrit avant la spec 39.
    const { remarquesDeSource } = await charger();

    const remarques = remarquesDeSource({
      table: "ventes",
      lignes: 9,
      colonnes: [{ nom: "ville", type: "texte" }],
    });

    expect(remarques).toEqual([]);
  });

  it("« Ignorer » retire le constat choisi et laisse les autres dans l'ordre", async () => {
    // Bug attrapé : « Ignorer » vide tout le volet, ou retire un autre constat que le choisi.
    const { remarquesDeSource, ignorer } = await charger();
    const avant = remarquesDeSource(PROFIL);
    const cible = avant.find((r) => r.genre === "dependance");
    expect(cible).toBeDefined();

    const apres = ignorer(avant, cible?.id ?? "");

    expect(apres).toEqual(avant.filter((r) => r.id !== cible?.id));
    expect(apres).toHaveLength(avant.length - 1);
    expect(apres.some((r) => r.genre === "dependance")).toBe(false);
  });

  it("« Ignorer » un identifiant inconnu rend la liste telle quelle", async () => {
    // Bug attrapé : une exception, ou le dernier constat retiré faute d'identifiant trouvé.
    const { remarquesDeSource, ignorer } = await charger();
    const avant = remarquesDeSource(PROFIL);

    expect(ignorer(avant, "inconnu")).toEqual(avant);
  });
});
