import { describe, expect, it } from "vitest";
import * as etatInterface from "@/lib/etatInterface";

// Spec 48 : rubrique Apparence, thème clair / sombre / selon le système (défaut), posé par la
// classe `dark` sur la racine avant le premier rendu, gardé dans l'état d'interface (spec 09).
// Le support suit sa marque, pas cette classe (spec 55, `features/visionneuse/theme.test.ts`).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `lib/theme.ts` :
// - `THEMES` : `["clair", "sombre", "systeme"]` ; `THEME_DEFAUT` : `"systeme"` ;
// - `estSombre(theme, systemeSombre)` : vrai si la classe `dark` doit être posée ;
// - `appliquerTheme(racine, theme, systemeSombre)` : pose ou retire la classe `"dark"` sur
//   `racine.classList` seulement, garde les autres classes, et rend
//   le booléen appliqué ;
// - `themeInitialDepuisStockage(stockage, systemeSombre)` : lit `CLE_ETAT` avant le premier rendu
//   (pour éviter un éclair clair) et rend si le mode sombre s'applique ;
// - `etatInterface.ts` : `EtatInterface` gagne `theme: "clair" | "sombre" | "systeme"` (défaut
//   `"systeme"`), relu et écrit par `lireEtat` / `ecrireEtat`.
//
// Module `theme.ts` chargé par import dynamique sur chemin variable : tant qu'il manque, chaque
// test échoue à l'exécution sans casser `tsc`.

type Theme = "clair" | "sombre" | "systeme";

interface ListeClasses {
  toggle: (classe: string, force?: boolean) => boolean;
}

interface ElementRacine {
  classList: ListeClasses;
}

interface ModuleTheme {
  THEMES: readonly Theme[];
  THEME_DEFAUT: Theme;
  estSombre: (theme: Theme, systemeSombre: boolean) => boolean;
  appliquerTheme: (racine: ElementRacine, theme: Theme, systemeSombre: boolean) => boolean;
  themeInitialDepuisStockage: (
    stockage: Pick<etatInterface.Stockage, "getItem">,
    systemeSombre: boolean,
  ) => boolean;
}

interface EtatAvecTheme extends etatInterface.EtatInterface {
  theme: Theme;
}

const CHEMIN = "./theme";

async function charger(): Promise<ModuleTheme> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleTheme;
}

function fausseRacine(initiales: string[] = []): ElementRacine & { classes: Set<string> } {
  const classes = new Set(initiales);
  return {
    classes,
    classList: {
      toggle(classe: string, force?: boolean) {
        const actif = force ?? !classes.has(classe);
        if (actif) classes.add(classe);
        else classes.delete(classe);
        return actif;
      },
    },
  };
}

function fauxStockage(
  initial: Record<string, string> = {},
): etatInterface.Stockage & { contenu: Map<string, string> } {
  const contenu = new Map(Object.entries(initial));
  return {
    contenu,
    get length() {
      return contenu.size;
    },
    key: (index) => [...contenu.keys()][index] ?? null,
    getItem: (cle) => contenu.get(cle) ?? null,
    setItem: (cle, valeur) => void contenu.set(cle, valeur),
    removeItem: (cle) => void contenu.delete(cle),
  };
}

describe("résolution du thème (clair, sombre, système)", () => {
  // Bug attrapé : valeur par défaut fixée à « clair » au lieu de « selon le système », ou option
  // manquante dans la liste des thèmes.
  it("déclare les trois thèmes et choisit « systeme » par défaut", async () => {
    const { THEMES, THEME_DEFAUT } = await charger();

    expect(THEMES).toEqual(["clair", "sombre", "systeme"]);
    expect(THEME_DEFAUT).toBe("systeme");
  });

  // Bug attrapé : « système » n'écoute pas la préférence du système, ou « clair » reste sombre
  // quand le système est sombre.
  it.each<[Theme, boolean, boolean]>([
    ["sombre", false, true],
    ["sombre", true, true],
    ["clair", false, false],
    ["clair", true, false],
    ["systeme", true, true],
    ["systeme", false, false],
  ])("thème %s avec système sombre=%s donne sombre=%s", async (theme, systeme, attendu) => {
    const { estSombre } = await charger();

    expect(estSombre(theme, systeme)).toBe(attendu);
  });
});

describe("application de la classe dark sur la racine", () => {
  // Bug attrapé : la classe `dark` n'est pas posée en mode sombre, ou reste collée au retour en
  // mode clair, ou écrase les autres classes de la racine.
  it("pose `dark` pour « sombre », la retire pour « clair », et garde les autres classes", async () => {
    const { appliquerTheme } = await charger();
    const racine = fausseRacine(["antialiased"]);

    expect(appliquerTheme(racine, "sombre", false)).toBe(true);
    expect(racine.classes.has("dark")).toBe(true);
    expect(racine.classes.has("antialiased")).toBe(true);

    expect(appliquerTheme(racine, "clair", true)).toBe(false);
    expect(racine.classes.has("dark")).toBe(false);
    expect(racine.classes.has("antialiased")).toBe(true);
  });

  // Bug attrapé : « système » reste figé à la dernière valeur au lieu de basculer quand la
  // préférence du système change.
  it("suit la préférence du système pour « systeme »", async () => {
    const { appliquerTheme } = await charger();
    const racine = fausseRacine();

    expect(appliquerTheme(racine, "systeme", true)).toBe(true);
    expect(racine.classes.has("dark")).toBe(true);

    expect(appliquerTheme(racine, "systeme", false)).toBe(false);
    expect(racine.classes.has("dark")).toBe(false);
  });
});

describe("initialisation avant premier rendu et persistance dans etatInterface", () => {
  // Bug attrapé : au rechargement, le script initial lit une autre clé que `CLE_ETAT` (éclair
  // clair en mode sombre) ou lève sur un JSON cassé.
  it("lit le thème depuis CLE_ETAT avant le premier rendu et retombe sur le système en cas d'erreur", async () => {
    const { themeInitialDepuisStockage } = await charger();

    const sombre = fauxStockage({
      [etatInterface.CLE_ETAT]: JSON.stringify({ version: 1, theme: "sombre" }),
    });
    const clair = fauxStockage({
      [etatInterface.CLE_ETAT]: JSON.stringify({ version: 1, theme: "clair" }),
    });
    const casse = fauxStockage({ [etatInterface.CLE_ETAT]: "{invalide" });
    const autreVersion = fauxStockage({
      [etatInterface.CLE_ETAT]: JSON.stringify({ version: 99, theme: "sombre" }),
    });

    expect(themeInitialDepuisStockage(sombre, false)).toBe(true);
    expect(themeInitialDepuisStockage(clair, true)).toBe(false);
    expect(themeInitialDepuisStockage(fauxStockage(), true)).toBe(true);
    expect(themeInitialDepuisStockage(fauxStockage(), false)).toBe(false);
    expect(themeInitialDepuisStockage(casse, true)).toBe(true);
    expect(themeInitialDepuisStockage(autreVersion, false)).toBe(false);
  });

  // Bug attrapé : le thème est stocké dans une clé localStorage à part au lieu de l'état
  // d'interface de la spec 09 (`constat:interface:v1`), ou une valeur invalide passe telle quelle.
  it("garde le thème dans etatInterface (défaut « systeme », aller-retour, valeur invalide ignorée)", () => {
    const stockage = fauxStockage();

    const defaut = etatInterface.lireEtat(stockage) as unknown as Partial<EtatAvecTheme>;
    expect(defaut.theme).toBe("systeme");

    const ecrit = { ...etatInterface.lireEtat(stockage), theme: "sombre" } as EtatAvecTheme;
    etatInterface.ecrireEtat(stockage, ecrit);
    expect((etatInterface.lireEtat(stockage) as unknown as Partial<EtatAvecTheme>).theme).toBe(
      "sombre",
    );

    const corrompu = fauxStockage({
      [etatInterface.CLE_ETAT]: JSON.stringify({ version: 1, theme: "violet" }),
    });
    expect((etatInterface.lireEtat(corrompu) as unknown as Partial<EtatAvecTheme>).theme).toBe(
      "systeme",
    );
  });
});
