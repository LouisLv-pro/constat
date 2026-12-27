import { describe, expect, it } from "vitest";

// Spec 49, « Mise en page selon la largeur », en-tête du support :
// en dessous de 560 pixels de panneau, les actions passent dans un menu « … », seuls restent le
// sélecteur de version et le badge de confiance (spec 29).
//
// Forme fixée par ces tests (module pur `features/support/enTete.ts`) :
// - `SEUIL_EN_TETE_COMPACT` : 560 ;
// - `repartirEnTeteSupport(largeurPanneau, actions)` rend :
//   `{ compact, selecteurVersionVisible, badgeConfianceVisible, enBarre, dansMenu, menuVisible }`.
//   - à 560 px et plus : `compact: false`, toutes les actions dans `enBarre`, `dansMenu: []`,
//     `menuVisible: false` ;
//   - sous 560 px : `compact: true`, `enBarre: []`, toutes les actions dans `dansMenu`,
//     `menuVisible: actions.length > 0` ;
//   - dans tous les cas : `selecteurVersionVisible: true` et `badgeConfianceVisible: true`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface ActionEnTete {
  id: string;
  libelle: string;
}

interface RepartitionEnTete<T> {
  compact: boolean;
  selecteurVersionVisible: true;
  badgeConfianceVisible: true;
  enBarre: T[];
  dansMenu: T[];
  menuVisible: boolean;
}

interface ModuleEnTeteSupport {
  SEUIL_EN_TETE_COMPACT: number;
  repartirEnTeteSupport: <T>(largeurPanneau: number, actions: readonly T[]) => RepartitionEnTete<T>;
}

const CHEMIN = "./enTete";

async function charger(): Promise<ModuleEnTeteSupport> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleEnTeteSupport;
}

const ACTIONS: readonly ActionEnTete[] = [
  { id: "telecharger", libelle: "Télécharger" },
  { id: "plein_ecran", libelle: "Plein écran" },
  { id: "modifier", libelle: "Modifier" },
  { id: "automatiser", libelle: "Automatiser" },
];

describe("repartirEnTeteSupport", () => {
  // Bug attrapé : sous 560 px, les boutons restent dans la barre et débordent ou s'empilent,
  // ou le sélecteur de version / badge de confiance disparaissent dans le menu « … ».
  it("sous 560 px de panneau, déplace toutes les actions dans le menu et garde version et badge", async () => {
    const { repartirEnTeteSupport, SEUIL_EN_TETE_COMPACT } = await charger();

    expect(SEUIL_EN_TETE_COMPACT).toBe(560);
    const resultat = repartirEnTeteSupport(559, ACTIONS);

    expect(resultat.compact).toBe(true);
    expect(resultat.selecteurVersionVisible).toBe(true);
    expect(resultat.badgeConfianceVisible).toBe(true);
    expect(resultat.enBarre).toEqual([]);
    expect(resultat.dansMenu).toEqual(ACTIONS);
    expect(resultat.menuVisible).toBe(true);
  });

  // Bug attrapé : la règle se déclenche à 560 px pile (`<=` au lieu de `<`) ou cache les actions
  // dans le menu alors que le panneau est assez large.
  it("à 560 px et plus, garde toutes les actions dans la barre sans menu « … »", async () => {
    const { repartirEnTeteSupport } = await charger();

    for (const largeur of [560, 720, 900]) {
      const resultat = repartirEnTeteSupport(largeur, ACTIONS);

      expect(resultat.compact).toBe(false);
      expect(resultat.selecteurVersionVisible).toBe(true);
      expect(resultat.badgeConfianceVisible).toBe(true);
      expect(resultat.enBarre).toEqual(ACTIONS);
      expect(resultat.dansMenu).toEqual([]);
      expect(resultat.menuVisible).toBe(false);
    }
  });

  // Bug attrapé : un bouton menu « … » vide reste affiché quand aucune action n'est disponible,
  // ou la liste reçue est modifiée en place.
  it("sans action disponible sous 560 px, n'affiche pas de menu vide et garde version et badge", async () => {
    const { repartirEnTeteSupport } = await charger();

    const resultat = repartirEnTeteSupport(420, []);

    expect(resultat.compact).toBe(true);
    expect(resultat.selecteurVersionVisible).toBe(true);
    expect(resultat.badgeConfianceVisible).toBe(true);
    expect(resultat.enBarre).toEqual([]);
    expect(resultat.dansMenu).toEqual([]);
    expect(resultat.menuVisible).toBe(false);
  });
});
