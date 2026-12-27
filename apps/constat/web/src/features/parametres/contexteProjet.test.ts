import { describe, expect, it } from "vitest";

// Spec 41, Paramètres, groupe « Projet », rubrique « Contexte » : la tête du projet ouvert, la
// taille de chaque section face à son budget, en barres.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/parametres/
// contexteProjet.ts` : `barresContexte(sections)` rend une barre par section, dans l'ordre reçu.
// Entrée : `{ nom, caracteres, budget }[]`. Sortie : `{ nom, caracteres, budget, part, depasse }[]`
// où `part` est `caracteres / budget` borné à 1 (largeur de la barre) et `depasse` vaut vrai quand
// `caracteres > budget` (les sources peuvent dépasser un budget réglé trop bas, spec 23). D'où
// viennent les tailles et les budgets (action du graphe `projet`) est laissé à l'implémentation.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface EntreeBarre {
  nom: string;
  caracteres: number;
  budget: number;
}
interface Barre extends EntreeBarre {
  part: number;
  depasse: boolean;
}
interface ModuleContexte {
  barresContexte: (sections: EntreeBarre[]) => Barre[];
}

const CHEMIN = "./contexteProjet";

async function charger(): Promise<ModuleContexte> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleContexte>;
  return module as ModuleContexte;
}

describe("barresContexte", () => {
  // Bug attrapé : une section vide ou pleine sans barre (le glossaire plein qui pèse sur le reste
  // ne se voit pas), ou l'ordre de la tête perdu.
  it("rend une barre par section, dans l'ordre", async () => {
    const { barresContexte } = await charger();
    const barres = barresContexte([
      { nom: "sources", caracteres: 6000, budget: 12000 },
      { nom: "glossaire", caracteres: 0, budget: 8000 },
      { nom: "memoire", caracteres: 4000, budget: 4000 },
    ]);
    expect(barres.map((b) => b.nom)).toEqual(["sources", "glossaire", "memoire"]);
  });

  // Bug attrapé : part calculée sur le total de la tête au lieu du budget de la section.
  it("calcule la part de chaque section face à son propre budget", async () => {
    const { barresContexte } = await charger();
    const [sources, glossaire, memoire] = barresContexte([
      { nom: "sources", caracteres: 6000, budget: 12000 },
      { nom: "glossaire", caracteres: 0, budget: 8000 },
      { nom: "memoire", caracteres: 4000, budget: 4000 },
    ]);
    expect(sources?.part).toBeCloseTo(0.5);
    expect(glossaire?.part).toBe(0);
    expect(memoire?.part).toBe(1);
    expect([sources?.depasse, glossaire?.depasse, memoire?.depasse]).toEqual([false, false, false]);
  });

  // Bug attrapé : barre qui déborde de son cadre, ou dépassement non signalé (un contrat réduit
  // à ses lignes obligatoires dépasse son budget sans que rien le dise).
  it("borne la barre à 1 et signale un dépassement du budget", async () => {
    const { barresContexte } = await charger();
    const [barre] = barresContexte([{ nom: "sources", caracteres: 15000, budget: 12000 }]);
    expect(barre?.part).toBe(1);
    expect(barre?.depasse).toBe(true);
  });

  // Bug attrapé : NaN ou Infinity dans la largeur d'une barre quand un budget est à zéro.
  it("garde une part finie quand le budget est nul", async () => {
    const { barresContexte } = await charger();
    const [barre] = barresContexte([{ nom: "skills", caracteres: 0, budget: 0 }]);
    expect(Number.isFinite(barre?.part)).toBe(true);
  });

  // Bug attrapé : erreur sur un projet sans aucune section à montrer.
  it("ne rend aucune barre sans section", async () => {
    const { barresContexte } = await charger();
    expect(barresContexte([])).toEqual([]);
  });
});
