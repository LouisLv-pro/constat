import { describe, expect, it } from "vitest";
import { IDS_RUBRIQUES } from "./rubriques";

// Spec 33, interface (Paramètres, groupe « Harnais ») : la rubrique « Usage et coût » marque les
// coûts estimés et le dit (« prix estimés d'après `modeles.json` ») ; les rubriques « Modèles » et
// « Usage et coût » existent dans le rail.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/parametres/usageCout.ts` :
// - `libelleCout(cout, origine)` : le coût d'une ligne du tableau, deux décimales (« 0,04 $ ») ;
//   origine `estime` : « (estimé) » à la suite ; `rapporte` : sans mention d'estimation ;
//   `inconnu` (ou `cout` nul) : « coût inconnu », sans « $ » ;
// - `notePrixEstimes(estime)` : la note sous le tableau quand `estime` (booléen rendu par
//   `lire_usage`) est vrai, qui nomme `modeles.json` ; `null` sinon.
// Les ids de rubriques `modeles` et `usage` sont ajoutés à `IDS_RUBRIQUES` (`rubriques.ts`).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Origine = "rapporte" | "estime" | "inconnu";

interface ModuleUsage {
  libelleCout: (cout: number | null, origine: Origine) => string;
  notePrixEstimes: (estime: boolean) => string | null;
}

const CHEMIN = "./usageCout";

async function charger(): Promise<ModuleUsage> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleUsage>;
  return module as ModuleUsage;
}

/** Les espaces insécables d'`Intl` se comparent comme des espaces. */
function normaliser(texte: string): string {
  return texte.replace(/\s/g, " ");
}

describe("libelleCout", () => {
  // Bug attrapé : un coût estimé s'affiche comme un coût réel : l'utilisateur compare à sa facture
  // et croit à une erreur.
  it("marque un coût estimé et ne marque pas un coût rapporté", async () => {
    const { libelleCout } = await charger();

    expect(normaliser(libelleCout(0.0412, "estime"))).toBe("0,04 $ (estimé)");
    expect(normaliser(libelleCout(0.0412, "rapporte"))).toBe("0,04 $");
  });

  // Bug attrapé : un coût inconnu (modèle sans prix) s'affiche « 0,00 $ » : le tableau sous-estime
  // sans le dire.
  it("dit « coût inconnu » plutôt qu'un montant quand le coût n'est pas connu", async () => {
    const { libelleCout } = await charger();

    const texte = normaliser(libelleCout(null, "inconnu"));

    expect(texte).toBe("coût inconnu");
    expect(texte).not.toContain("$");
  });

  // Bug attrapé : un petit coût s'affiche « 0,00 $ ».
  it("n'affiche pas 0,00 $ pour un coût estimé non nul", async () => {
    const { libelleCout } = await charger();

    const texte = normaliser(libelleCout(0.0003, "estime"));

    expect(texte).not.toContain("0,00 $");
    expect(texte).toContain("(estimé)");
  });
});

describe("notePrixEstimes", () => {
  // Bug attrapé : la note « prix estimés » manque quand le tableau contient des estimations, ou
  // ne dit pas où corriger le prix.
  it("nomme modeles.json quand des prix sont estimés", async () => {
    const { notePrixEstimes } = await charger();

    const note = notePrixEstimes(true);

    expect(note).toContain("modeles.json");
    expect(note).toMatch(/estimés/);
  });

  // Bug attrapé : la note s'affiche aussi quand tous les coûts viennent du fournisseur.
  it("ne rend rien quand aucun coût n'est estimé", async () => {
    const { notePrixEstimes } = await charger();

    expect(notePrixEstimes(false)).toBeNull();
  });
});

describe("rubriques du groupe Harnais", () => {
  // Bug attrapé : la liste des modèles et le tableau d'usage n'ont pas de rubrique dans le rail
  // (ids absents de `IDS_RUBRIQUES`, donc pas de lien ni de raccourci).
  it("ajoute les rubriques Modèles et Usage et coût après Général, avant À propos", () => {
    const ids: readonly string[] = IDS_RUBRIQUES;

    expect(ids).toContain("modeles");
    expect(ids).toContain("usage");
    expect(ids.indexOf("modeles")).toBeGreaterThan(ids.indexOf("general"));
    expect(ids.indexOf("usage")).toBeGreaterThan(ids.indexOf("general"));
    expect(ids.indexOf("modeles")).toBeLessThan(ids.indexOf("a-propos"));
    expect(ids.indexOf("usage")).toBeLessThan(ids.indexOf("a-propos"));
  });
});
