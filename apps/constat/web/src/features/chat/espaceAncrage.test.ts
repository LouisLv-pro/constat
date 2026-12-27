import { describe, expect, it } from "vitest";

// Spec 63, « Ancrage sans saut » : l'espace ajouté sous la réponse garde le message ancré en
// haut de la vue, sans plus.
//
// Forme fixée par l'agent principal, module pur `features/chat/defilement.ts` :
// `espaceAncrage({ hauteurVue, hautAncre, finContenu })` rend
// `max(0, hauteurVue - (finContenu - hautAncre) - 32)` (16 px au-dessus du message ancré, 16 px
// de marge basse de la liste). `hautAncre` et `finContenu` sont dans le repère de la zone qui
// défile.
// Chargé à l'exécution : tant que la fonction manque, chaque test échoue, pas la compilation.

interface Mesure {
  hauteurVue: number;
  hautAncre: number;
  finContenu: number;
}
interface ModuleDefilement {
  espaceAncrage: (mesure: Mesure) => number;
}

const CHEMIN = "./defilement";

async function charger(): Promise<ModuleDefilement> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleDefilement;
}

describe("espaceAncrage", () => {
  // Bug attrapé : l'espace reste fixe (`75dvh`) au lieu de compléter la vue au plus juste.
  it("vaut la hauteur manquante quand le tour est plus court que la vue", async () => {
    const { espaceAncrage } = await charger();
    expect(espaceAncrage({ hauteurVue: 800, hautAncre: 0, finContenu: 300 })).toBe(468);
  });

  // Bug attrapé : `finContenu` pris comme hauteur du tour, sans retrancher le haut du message
  // ancré (l'espace tombe à zéro dès que le fil est long).
  it("ne dépend que de la hauteur du dernier tour, pas de sa position dans le fil", async () => {
    const { espaceAncrage } = await charger();
    expect(espaceAncrage({ hauteurVue: 800, hautAncre: 2000, finContenu: 2300 })).toBe(468);
  });

  // Bug attrapé : les marges oubliées (le message ancré ne vient pas tout à fait en haut).
  it("retire les 32 px de marges quand le tour est encore vide", async () => {
    const { espaceAncrage } = await charger();
    expect(espaceAncrage({ hauteurVue: 800, hautAncre: 500, finContenu: 500 })).toBe(768);
  });

  // Bug attrapé : l'espace ne rétrécit pas quand la réponse grandit.
  it("rétrécit d'autant que la réponse grandit", async () => {
    const { espaceAncrage } = await charger();
    const avant = espaceAncrage({ hauteurVue: 800, hautAncre: 100, finContenu: 400 });
    const apres = espaceAncrage({ hauteurVue: 800, hautAncre: 100, finContenu: 550 });
    expect(avant - apres).toBe(150);
  });

  // Bug attrapé : un espace résiduel quand le tour remplit tout juste la vue.
  it("vaut zéro quand le tour remplit exactement la vue", async () => {
    const { espaceAncrage } = await charger();
    expect(espaceAncrage({ hauteurVue: 800, hautAncre: 100, finContenu: 868 })).toBe(0);
  });

  // Bug attrapé : une valeur négative passée en hauteur CSS quand le tour dépasse la vue.
  it.each([
    { hauteurVue: 800, hautAncre: 100, finContenu: 869 },
    { hauteurVue: 800, hautAncre: 100, finContenu: 5000 },
    { hauteurVue: 20, hautAncre: 0, finContenu: 0 },
  ])("n'est jamais négatif (%o)", async (mesure) => {
    const { espaceAncrage } = await charger();
    expect(espaceAncrage(mesure)).toBe(0);
  });
});
