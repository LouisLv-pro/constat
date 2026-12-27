import { describe, expect, it } from "vitest";

// Spec 29 : sous un texte à revoir, la proposition est affichée avec « Reprendre ». Le clic remplit
// le champ de correction avec la proposition ; rien n'est envoyé seul.
//
// Forme fixée par ces tests : `textesARevoir.ts` gagne `reprendre(saisies, texte)`, qui rend les
// saisies avec le champ du chemin de `texte` remplacé par sa `proposition` (sans la modifier en
// place). Sans proposition, les saisies sont rendues telles quelles. `TexteARevoir` gagne
// `proposition?: string`. Chargé à l'exécution : tant que l'export manque, chaque test échoue.

interface TexteARevoir {
  chemin: string;
  texte: string;
  nombres: (string | number)[];
  proposition?: string;
}

interface ModuleTextes {
  champsInitiaux: (textes: TexteARevoir[]) => Record<string, string>;
  corrections: (textes: TexteARevoir[], saisies: Record<string, string>) => Record<string, string>;
  reprendre: (saisies: Record<string, string>, texte: TexteARevoir) => Record<string, string>;
}

const CHEMIN = "./textesARevoir";

async function charger(): Promise<ModuleTextes> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleTextes>;
  return module as ModuleTextes;
}

const TITRE = "sections[0].diapositives[0].titre";
const AVEC: TexteARevoir = {
  chemin: TITRE,
  texte: "Lyon gagne 12 %",
  nombres: ["12 %"],
  proposition: "Lyon gagne 9 %",
};
const SANS: TexteARevoir = {
  chemin: "conclusion[0]",
  texte: "Lille progresse de 3 %",
  nombres: ["3 %"],
};
const textes: TexteARevoir[] = [AVEC, SANS];

describe("reprendre", () => {
  it("remplit le champ de correction avec la proposition", async () => {
    const { champsInitiaux, reprendre } = await charger();

    const saisies = reprendre(champsInitiaux(textes), AVEC);

    expect(saisies[TITRE]).toBe("Lyon gagne 9 %");
  });

  it("ne touche pas aux autres champs", async () => {
    const { champsInitiaux, reprendre } = await charger();
    const avant = { ...champsInitiaux(textes), "conclusion[0]": "Soutenir Lille" };

    const saisies = reprendre(avant, AVEC);

    expect(saisies["conclusion[0]"]).toBe("Soutenir Lille");
  });

  it("ne modifie pas les saisies reçues", async () => {
    const { champsInitiaux, reprendre } = await charger();
    const avant = champsInitiaux(textes);

    reprendre(avant, AVEC);

    expect(avant[TITRE]).toBe("Lyon gagne 12 %");
  });

  it("laisse les saisies telles quelles quand le texte n'a pas de proposition", async () => {
    const { champsInitiaux, reprendre } = await charger();
    const avant = champsInitiaux(textes);

    expect(reprendre(avant, SANS)).toEqual(avant);
  });

  it("envoie la proposition reprise en correction, et rien d'autre", async () => {
    const { champsInitiaux, corrections, reprendre } = await charger();

    const saisies = reprendre(champsInitiaux(textes), AVEC);

    expect(corrections(textes, saisies)).toEqual({ [TITRE]: "Lyon gagne 9 %" });
  });
});
