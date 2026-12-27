import { describe, expect, it, vi } from "vitest";
import * as rubriques from "./rubriques";

// Spec 22 (partie E) : chaque lien direct ouvre les Paramètres sur la rubrique demandée (spec 13).
//
// Forme fixée par ces tests (la spec ne la nomme pas) : `LIENS_DIRECTS` dans `rubriques.ts`, la
// table « lien → id de rubrique » que chaque composant passe à la fenêtre (prop `rubrique` de
// `Parametres`). Le câblage dans chaque composant n'est pas couvert ici (pas de DOM de test).

const ATTENDU = {
  completude: "donnees", // complétude du contrat sous une source
  documentLu: "connaissances", // « Lu : » d'un document
  cleAbsente: "fournisseurs", // erreur de clé absente (spec 72 : la clé vit dans Fournisseurs)
  automatisationCreee: "automatisations", // « Automatisation créée »
  mentionsVides: "connaissances", // liste `@` vide
  commandesVides: "skills", // liste `/` vide
  sortieCoupee: "general", // réponse coupée par la limite de sortie (spec 81)
};

function liensDirects(): Record<string, string> {
  const table = (rubriques as unknown as Record<string, unknown>).LIENS_DIRECTS;
  expect(table, "rubriques.ts doit exporter LIENS_DIRECTS").toBeTypeOf("object");
  return table as Record<string, string>;
}

describe("LIENS_DIRECTS", () => {
  // Les ids attendus sont ceux de `RUBRIQUES` (`Parametres.tsx`) : un id inconnu ferait ouvrir la
  // première rubrique (`rubriqueInitiale`), sans erreur visible.
  it("porte les sept liens directs des specs, chacun vers sa rubrique", () => {
    expect(liensDirects()).toEqual(ATTENDU);
  });

  it("ne pointe que vers des rubriques qui existent", () => {
    const ids = idsRubriques();

    for (const cible of Object.values(liensDirects())) expect(ids).toContain(cible);
  });
});

// Formes fixées par ces tests (la spec ne les nomme pas), dans `rubriques.ts` :
// - `IDS_RUBRIQUES: readonly string[]` : les ids des rubriques de la fenêtre (ceux de `RUBRIQUES`
//   dans `Parametres.tsx`, qui devrait s'en servir) ;
// - `rubriqueOuverte(demandee: string | null, retenue: string | null): string | null` : la
//   rubrique demandée par un lien direct si elle existe, sinon la rubrique retenue.
// Lues par l'espace de noms : tant qu'elles manquent, chaque test échoue, pas la compilation.

const IDS_PARAMETRES = [
  "donnees",
  "glossaire",
  "contexte-metier",
  "connaissances",
  "marque",
  "memoire",
  "automatisations",
  "general",
  "cles",
  "skills",
  "agents",
  "a-propos",
];

function idsRubriques(): readonly string[] {
  const ids = (rubriques as unknown as Record<string, unknown>).IDS_RUBRIQUES;
  expect(Array.isArray(ids), "rubriques.ts doit exporter IDS_RUBRIQUES").toBe(true);
  return ids as readonly string[];
}

type RubriqueOuverte = (demandee: string | null, retenue: string | null) => string | null;

function rubriqueOuverte(demandee: string | null, retenue: string | null): string | null {
  const fonction = (rubriques as unknown as Record<string, unknown>).rubriqueOuverte;
  expect(fonction, "rubriques.ts doit exporter rubriqueOuverte").toBeTypeOf("function");
  return (fonction as RubriqueOuverte)(demandee, retenue);
}

describe("IDS_RUBRIQUES", () => {
  it("porte chaque rubrique de la fenêtre des Paramètres, sans doublon", () => {
    const ids = idsRubriques();

    expect(ids).toEqual(expect.arrayContaining(IDS_PARAMETRES));
    expect(new Set(ids).size).toBe(ids.length);
  });
});

describe("rubriqueOuverte", () => {
  it("ouvre la rubrique demandée par un lien direct plutôt que la retenue", () => {
    expect(rubriqueOuverte("cles", "marque")).toBe("cles");
  });

  it("retombe sur la rubrique retenue si la demandée n'existe pas", () => {
    expect(rubriqueOuverte("disparue", "marque")).toBe("marque");
  });

  it("ouvre la rubrique retenue sans lien direct", () => {
    expect(rubriqueOuverte(null, "marque")).toBe("marque");
  });

  it("ne change pas la rubrique retenue : après un lien direct puis une fermeture, la fenêtre rouvre la retenue", () => {
    // Bug attrapé : le lien direct enregistre sa rubrique comme choix de l'utilisateur.
    const stockage = new Map<string, string>();
    const faux = {
      getItem: (cle: string) => stockage.get(cle) ?? null,
      setItem: (cle: string, valeur: string) => void stockage.set(cle, valeur),
      removeItem: (cle: string) => void stockage.delete(cle),
    };
    vi.stubGlobal("localStorage", faux);
    try {
      rubriques.retenirRubrique("marque");

      expect(rubriqueOuverte("cles", rubriques.lireRubriqueRetenue())).toBe("cles");
      // La fenêtre se ferme ; à la réouverture sans lien direct :
      expect(rubriques.lireRubriqueRetenue()).toBe("marque");
      expect(rubriqueOuverte(null, rubriques.lireRubriqueRetenue())).toBe("marque");
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
