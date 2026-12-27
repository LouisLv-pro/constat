import { describe, expect, it } from "vitest";

// Spec 61, « Mémoire du poste » : le dernier niveau de réflexion choisi pour un modèle est gardé
// dans l'état d'interface (spec 09) et proposé à la conversation suivante avec ce modèle.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module `lib/etatInterface.ts` :
// - `lireReflexion(etat, modele)` : le dernier niveau gardé pour `modele`, ou `null` ;
// - `ecrireReflexion(etat, modele, niveau)` : rend un nouvel état sans muter l'ancien ; `null`
//   (« Auto ») retire le niveau gardé pour ce modèle ;
// - le champ de l'état s'appelle `reflexions` (id de modèle -> niveau) ; `lireEtat` n'en garde que
//   les niveaux des cinq valeurs (`low` à `max`).
// Chargé à l'exécution : tant que les fonctions manquent, chaque test échoue, pas la compilation.

interface Stockage {
  readonly length: number;
  key: (index: number) => string | null;
  getItem: (cle: string) => string | null;
  setItem: (cle: string, valeur: string) => void;
  removeItem: (cle: string) => void;
}

type Etat = Record<string, unknown>;

interface ModuleEtat {
  CLE_ETAT: string;
  lireEtat: (stockage: Stockage) => Etat;
  ecrireEtat: (stockage: Stockage, etat: Etat) => void;
  mettreAJourEtat: (stockage: Stockage, transformer: (etat: Etat) => Etat) => Etat;
  lireReflexion: (etat: Etat, modele: string) => string | null;
  ecrireReflexion: (etat: Etat, modele: string, niveau: string | null) => Etat;
}

const CHEMIN = "./etatInterface";

async function charger(): Promise<ModuleEtat> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleEtat>;
  expect(typeof module.lireReflexion).toBe("function");
  expect(typeof module.ecrireReflexion).toBe("function");
  return module as ModuleEtat;
}

function faux(initial: Record<string, string> = {}): Stockage {
  const contenu = new Map(Object.entries(initial));
  return {
    get length() {
      return contenu.size;
    },
    key: (index) => [...contenu.keys()][index] ?? null,
    getItem: (cle) => contenu.get(cle) ?? null,
    setItem: (cle, valeur) => void contenu.set(cle, valeur),
    removeItem: (cle) => void contenu.delete(cle),
  };
}

const HAIKU = "anthropic:claude-haiku-5-5";
const SONNET = "openrouter:anthropic/claude-sonnet-5.5";

describe("niveau de réflexion gardé par modèle", () => {
  // Bug attrapé : le niveau est gardé en mémoire de la page seulement, ou `lireEtat` (qui
  // reconstruit l'état champ par champ) oublie le nouveau champ : rien n'est repris à la
  // conversation suivante.
  it("reprend le dernier niveau d'un modèle d'une conversation à l'autre", async () => {
    const { lireEtat, mettreAJourEtat, lireReflexion, ecrireReflexion } = await charger();
    const stockage = faux();

    mettreAJourEtat(stockage, (etat) => ecrireReflexion(etat, HAIKU, "low"));
    mettreAJourEtat(stockage, (etat) => ecrireReflexion(etat, HAIKU, "high"));

    expect(lireReflexion(lireEtat(stockage), HAIKU)).toBe("high");
  });

  // Bug attrapé : un seul niveau pour tout le poste : choisir pour Sonnet change celui de
  // Haiku.
  it("garde un niveau par modèle, sans mélange", async () => {
    const { lireEtat, mettreAJourEtat, lireReflexion, ecrireReflexion } = await charger();
    const stockage = faux();

    mettreAJourEtat(stockage, (etat) => ecrireReflexion(etat, HAIKU, "low"));
    mettreAJourEtat(stockage, (etat) => ecrireReflexion(etat, SONNET, "max"));
    const etat = lireEtat(stockage);

    expect(lireReflexion(etat, HAIKU)).toBe("low");
    expect(lireReflexion(etat, SONNET)).toBe("max");
    expect(lireReflexion(etat, "deepseek:deepseek-chat")).toBeNull();
  });

  // Bug attrapé : revenir à « Auto » n'efface pas la mémoire : l'ancien niveau revient à la
  // conversation suivante.
  it("retire le niveau gardé quand l'utilisateur revient à Auto", async () => {
    const { lireEtat, mettreAJourEtat, lireReflexion, ecrireReflexion } = await charger();
    const stockage = faux();

    mettreAJourEtat(stockage, (etat) => ecrireReflexion(etat, HAIKU, "high"));
    mettreAJourEtat(stockage, (etat) => ecrireReflexion(etat, HAIKU, null));

    expect(lireReflexion(lireEtat(stockage), HAIKU)).toBeNull();
  });

  // Bug attrapé : `ecrireReflexion` mute l'état reçu (un composant React ne voit pas le
  // changement, ou l'état d'avant change aussi).
  it("rend un nouvel état sans muter l'ancien", async () => {
    const { lireEtat, lireReflexion, ecrireReflexion } = await charger();
    const avant = lireEtat(faux());

    const apres = ecrireReflexion(avant, HAIKU, "medium");

    expect(lireReflexion(apres, HAIKU)).toBe("medium");
    expect(lireReflexion(avant, HAIKU)).toBeNull();
  });

  // Bug attrapé : une valeur abîmée du stockage (modifiée à la main, ancienne version) part au
  // serveur, qui la refuse à chaque message.
  it("ignore à la lecture une valeur qui n'est pas un des cinq niveaux", async () => {
    const { CLE_ETAT, lireEtat, lireReflexion } = await charger();
    const brut = JSON.stringify({
      version: 1,
      reflexions: { [HAIKU]: "ultra", [SONNET]: "xhigh", "deepseek:deepseek-chat": 3 },
    });

    const etat = lireEtat(faux({ [CLE_ETAT]: brut }));

    expect(lireReflexion(etat, HAIKU)).toBeNull();
    expect(lireReflexion(etat, SONNET)).toBe("xhigh");
    expect(lireReflexion(etat, "deepseek:deepseek-chat")).toBeNull();
  });
});
