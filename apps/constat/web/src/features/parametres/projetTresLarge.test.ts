import { describe, expect, it } from "vitest";

// Spec 36, section « Projet très large » : quand le nom et le type de toutes les colonnes ne
// tiennent pas sous le budget de la tête, l'interface affiche un avertissement dans la rubrique
// Données :
// « Ce projet dépasse ce que le modèle peut lire d'un coup : n colonnes ne lui sont pas montrées. »
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/parametres/
// projetTresLarge.ts` :
// - `avertissementColonnesNonListees(nonListees: number): string | null` :
//   rend `null` quand toutes les colonnes sont montrées (`<= 0` ou valeur non finie), et le
//   message d'avertissement de la spec sinon.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface ModuleProjetTresLarge {
  avertissementColonnesNonListees: (nonListees: number) => string | null;
}

const CHEMIN = "./projetTresLarge";

async function charger(): Promise<ModuleProjetTresLarge> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleProjetTresLarge>;
  return module as ModuleProjetTresLarge;
}

describe("avertissementColonnesNonListees", () => {
  // Bug attrapé : avertissement manquant ou texte différent de la spec quand plusieurs colonnes
  // ne tiennent pas dans la tête.
  it("rend l'avertissement exact de la spec quand plusieurs colonnes ne sont pas listées", async () => {
    const { avertissementColonnesNonListees } = await charger();

    expect(avertissementColonnesNonListees(12)).toBe(
      "Ce projet dépasse ce que le modèle peut lire d'un coup : 12 colonnes ne lui sont pas montrées.",
    );
  });

  // Bug attrapé : bannière d'avertissement affichée même quand toutes les colonnes tiennent.
  it("ne rend rien quand aucune colonne n'est omise", async () => {
    const { avertissementColonnesNonListees } = await charger();

    expect(avertissementColonnesNonListees(0)).toBeNull();
  });

  // Bug attrapé : valeur négative ou NaN rendant un texte absurde (« -3 colonnes » / « NaN »).
  it("se tait sur une valeur négative ou non finie", async () => {
    const { avertissementColonnesNonListees } = await charger();

    expect(avertissementColonnesNonListees(-5)).toBeNull();
    expect(avertissementColonnesNonListees(Number.NaN)).toBeNull();
  });

  // Bug attrapé : seuil off-by-one (`> 1` au lieu de `> 0`) qui cache l'avertissement à 1 colonne.
  it("avertit dès qu'une colonne n'est pas listée", async () => {
    const { avertissementColonnesNonListees } = await charger();

    const message = avertissementColonnesNonListees(1);
    expect(message).not.toBeNull();
    expect(message).toContain("Ce projet dépasse ce que le modèle peut lire d'un coup : 1 ");
  });
});
