import { describe, expect, it } from "vitest";
import * as etatInterface from "./etatInterface";

// Spec 43, « Palette » : les dix derniers objets ouverts sont gardés sur le poste, dans le module
// unique d'état d'interface (`lib/etatInterface.ts`, clé `constat:interface:v1`, spec 09).
//
// Forme fixée par ces tests dans `lib/etatInterface.ts` :
// - `MAX_RECENTS` : 10 ;
// - `EtatInterface` gagne `recents: string[]` (par défaut `[]`) ;
// - `enregistrerRecent(etat, id)` : place `id` en tête de `etat.recents`, retire un doublon
//   éventuel, coupe à `MAX_RECENTS` (10), ne modifie pas l'état reçu ; ignore un `id` vide.
// Lu par l'espace de noms : tant que ces ajouts manquent, chaque test échoue, pas la compilation.

interface Stockage {
  readonly length: number;
  key: (index: number) => string | null;
  getItem: (cle: string) => string | null;
  setItem: (cle: string, valeur: string) => void;
  removeItem: (cle: string) => void;
}

type EtatAvecRecents = etatInterface.EtatInterface & { recents?: string[] };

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

function moduleRecents(): {
  MAX_RECENTS: number;
  enregistrerRecent: (etat: EtatAvecRecents, id: string) => EtatAvecRecents;
} {
  const ns = etatInterface as unknown as Record<string, unknown>;
  expect(ns.MAX_RECENTS, "etatInterface.ts doit exporter MAX_RECENTS").toBeTypeOf("number");
  expect(ns.enregistrerRecent, "etatInterface.ts doit exporter enregistrerRecent").toBeTypeOf(
    "function",
  );
  return {
    MAX_RECENTS: ns.MAX_RECENTS as number,
    enregistrerRecent: ns.enregistrerRecent as (
      etat: EtatAvecRecents,
      id: string,
    ) => EtatAvecRecents,
  };
}

describe("objets récents dans etatInterface", () => {
  // Bug attrapé : `MAX_RECENTS` absent ou différent de 10 (la spec en demande dix).
  it("plafonne à dix objets récents et initialise recents à []", () => {
    const { MAX_RECENTS } = moduleRecents();
    const etat = etatInterface.lireEtat(faux()) as EtatAvecRecents;

    expect(MAX_RECENTS).toBe(10);
    expect(etat.recents).toEqual([]);
  });

  // Bug attrapé : un objet rouvert apparaît en double ou reste à son ancienne position au lieu de
  // remonter en tête, ou l'état reçu est modifié en place.
  it("met l'objet en tête, dédoublonne sans muter, et coupe à dix", () => {
    const { enregistrerRecent } = moduleRecents();
    const initial = etatInterface.lireEtat(faux()) as EtatAvecRecents;

    let etat = initial;
    for (let i = 1; i <= 12; i++) {
      etat = enregistrerRecent(etat, `objet:${i}`);
    }

    expect(etat.recents).toEqual([
      "objet:12",
      "objet:11",
      "objet:10",
      "objet:9",
      "objet:8",
      "objet:7",
      "objet:6",
      "objet:5",
      "objet:4",
      "objet:3",
    ]);
    // Rouvrir un objet déjà présent le remonte en tête sans le dupliquer.
    const remonte = enregistrerRecent(etat, "objet:5");
    expect(remonte.recents?.[0]).toBe("objet:5");
    expect(remonte.recents).toHaveLength(10);
    expect(remonte.recents?.filter((id) => id === "objet:5")).toHaveLength(1);
    // L'état d'origine n'a pas été muté.
    expect(initial.recents).toEqual([]);
  });

  // Bug attrapé : les récents sont perdus au rechargement, ou une donnée corrompue dans `recents`
  // fait lever `lireEtat`.
  it("persiste recents sous constat:interface:v1 et filtre les valeurs invalides à la lecture", () => {
    const { enregistrerRecent } = moduleRecents();
    const stockage = faux();
    const etat = enregistrerRecent(
      enregistrerRecent(etatInterface.lireEtat(stockage) as EtatAvecRecents, "projet:ventes"),
      "support:bilan",
    );

    etatInterface.ecrireEtat(stockage, etat);
    const relu = etatInterface.lireEtat(stockage) as EtatAvecRecents;
    expect(relu.recents).toEqual(["support:bilan", "projet:ventes"]);

    // Données corrompues (non-chaînes, plus de 10 entrées) : nettoyées sans erreur.
    stockage.setItem(
      etatInterface.CLE_ETAT,
      JSON.stringify({
        version: 1,
        recents: ["a", 42, null, "b", "", "c", "d", "e", "f", "g", "h", "i", "j", "k"],
      }),
    );
    const nettoye = etatInterface.lireEtat(stockage) as EtatAvecRecents;
    expect(nettoye.recents).toEqual(["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"]);
  });
});
