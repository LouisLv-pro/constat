import { describe, expect, it } from "vitest";

// Spec 33, interface : dans l'en-tête du fil, le coût, son origine et la part de l'entrée lue en
// cache. Exemple de la spec : « 0,04 $ (estimé), dont 62 % de l'entrée lue en cache ».
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/coutFil.ts` :
// `texteCoutFil(usage)` rend le texte de l'en-tête, `usage` étant l'état `usage` du fil
// (`{ entree, cache_lu, cache_ecrit, sortie, cout, origine }`, `cout` nul quand l'origine est
// `inconnu`) ; il rend une chaîne vide pour un fil sans `usage` (fil plus ancien). La part lue en
// cache vaut `cache_lu / (entree + cache_lu + cache_ecrit)`, arrondie au pour cent, et n'apparaît
// que si elle est positive.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Usage {
  entree: number;
  cache_lu: number;
  cache_ecrit: number;
  sortie: number;
  cout: number | null;
  origine: "rapporte" | "estime" | "inconnu";
}

interface ModuleCoutFil {
  texteCoutFil: (usage: Usage | undefined) => string;
}

const CHEMIN = "./coutFil";

async function charger(): Promise<ModuleCoutFil> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleCoutFil>;
  return module as ModuleCoutFil;
}

/** Les espaces insécables d'`Intl` se comparent comme des espaces. */
function normaliser(texte: string): string {
  return texte.replace(/\s/g, " ");
}

const ESTIME: Usage = {
  entree: 380,
  cache_lu: 620,
  cache_ecrit: 0,
  sortie: 150,
  cout: 0.0412,
  origine: "estime",
};

describe("texteCoutFil", () => {
  // Bug attrapé : le coût, son origine ou la part lue en cache manque ou change de forme par
  // rapport à l'exemple de la spec.
  it("écrit l'exemple de la spec : coût estimé et part lue en cache", async () => {
    const { texteCoutFil } = await charger();

    expect(normaliser(texteCoutFil(ESTIME))).toBe(
      "0,04 $ (estimé), dont 62 % de l'entrée lue en cache",
    );
  });

  // Bug attrapé : « dont 0 % lus en cache » s'affiche dans un fil sans cache.
  it("n'ajoute pas la part lue en cache quand elle est nulle", async () => {
    const { texteCoutFil } = await charger();

    const texte = normaliser(texteCoutFil({ ...ESTIME, entree: 1000, cache_lu: 0 }));

    expect(texte).toBe("0,04 $ (estimé)");
  });

  // Bug attrapé : un coût rapporté par le fournisseur est présenté comme estimé (ou l'inverse) :
  // l'utilisateur ne sait pas s'il peut s'y fier.
  it("dit l'origine du coût : estimé, rapporté, ou inconnu", async () => {
    const { texteCoutFil } = await charger();

    const estime = normaliser(texteCoutFil({ ...ESTIME, cache_lu: 0 }));
    const rapporte = normaliser(texteCoutFil({ ...ESTIME, cache_lu: 0, origine: "rapporte" }));
    const inconnu = normaliser(
      texteCoutFil({ ...ESTIME, cache_lu: 0, cout: null, origine: "inconnu" }),
    );

    expect(estime).toContain("estimé");
    expect(rapporte).not.toContain("estimé");
    expect(rapporte).toContain("0,04 $");
    expect(inconnu).toContain("inconnu");
    expect(inconnu).not.toContain("$");
  });

  // Bug attrapé : un petit coût s'affiche « 0,00 $ » et laisse croire que le fil est gratuit.
  it("n'affiche pas 0,00 $ pour un coût non nul", async () => {
    const { texteCoutFil } = await charger();

    const texte = normaliser(texteCoutFil({ ...ESTIME, cache_lu: 0, cout: 0.0003 }));

    expect(texte).not.toContain("0,00 $");
    expect(texte).toContain("$");
  });

  // Bug attrapé : la part est tronquée au lieu d'être arrondie, ou calculée sur la seule entrée
  // hors cache.
  it("arrondit la part lue en cache au pour cent, sur toute l'entrée", async () => {
    const { texteCoutFil } = await charger();

    const texte = normaliser(texteCoutFil({ ...ESTIME, entree: 200, cache_lu: 100 }));

    expect(texte).toContain("33 %");
  });

  // Bug attrapé : un fil enregistré avant la spec (sans `usage`) fait lever l'en-tête.
  it("rend une chaîne vide pour un fil sans usage", async () => {
    const { texteCoutFil } = await charger();

    expect(texteCoutFil(undefined)).toBe("");
  });
});
