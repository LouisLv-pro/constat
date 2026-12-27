import { describe, expect, it, vi } from "vitest";

// Spec 22 (partie E) : toute suppression passe par la même boîte de confirmation (`AlertDialog`),
// qui nomme l'objet et dit ce qui est perdu ; rien n'est supprimé avant l'accord.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `lib/suppression.ts` que la boîte
// commune utilise :
// - `GENRES_SUPPRESSION` : la liste fermée des genres supprimables ;
// - `confirmationSuppression(genre, nom)` : `{ titre, perte }`, le titre nomme l'objet, `perte`
//   dit ce qui est perdu ;
// - `creerSuppression(supprimer)` : `{ demander(objet), annuler(), confirmer(), enAttente() }`.
//   `demander` ne supprime rien ; `annuler` ne supprime rien et ferme ; `confirmer` appelle
//   `supprimer(objet)` une seule fois et ferme. `enAttente()` rend l'objet en attente, ou `null`
//   (boîte fermée).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Genre = "source" | "automatisation" | "skill" | "agent" | "evenement" | "document";

interface Confirmation {
  titre: string;
  perte: string;
}

interface Suppression<T> {
  demander: (objet: T) => void;
  annuler: () => void;
  confirmer: () => Promise<void>;
  enAttente: () => T | null;
}

interface ModuleSuppression {
  GENRES_SUPPRESSION: readonly string[];
  confirmationSuppression: (genre: Genre, nom: string) => Confirmation;
  creerSuppression: <T>(supprimer: (objet: T) => unknown) => Suppression<T>;
}

const CHEMIN = "./suppression";

async function charger(): Promise<ModuleSuppression> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleSuppression>;
  return module as ModuleSuppression;
}

const GENRES: Genre[] = ["source", "automatisation", "skill", "agent", "evenement", "document"];

// Un nom par genre, tel que l'interface l'affiche.
const NOMS: Record<Genre, string> = {
  source: "ventes.csv",
  automatisation: "Bilan mensuel",
  skill: "/bilan",
  agent: "documenter-ventes",
  evenement: "Promotion de printemps",
  document: "Rapport annuel 2025",
};

describe("GENRES_SUPPRESSION", () => {
  it("couvre exactement les six genres supprimables de la spec", async () => {
    const { GENRES_SUPPRESSION } = await charger();

    expect([...GENRES_SUPPRESSION].sort()).toEqual([...GENRES].sort());
  });
});

describe("confirmationSuppression", () => {
  it.each(GENRES)("nomme l'objet (%s) dans le titre et dit ce qui est perdu", async (genre) => {
    const { confirmationSuppression } = await charger();

    const { titre, perte } = confirmationSuppression(genre, NOMS[genre]);

    expect(titre).toContain(NOMS[genre]);
    expect(perte.trim()).not.toBe("");
  });

  it("dit une perte différente pour chaque genre", async () => {
    const { confirmationSuppression } = await charger();

    const pertes = GENRES.map((genre) => confirmationSuppression(genre, "objet").perte);

    expect(new Set(pertes).size).toBe(GENRES.length);
  });
});

describe("creerSuppression", () => {
  it("demander ouvre la confirmation sans rien supprimer", async () => {
    const { creerSuppression } = await charger();
    const supprimer = vi.fn();
    const suppression = creerSuppression<string>(supprimer);

    suppression.demander("ventes");

    expect(suppression.enAttente()).toBe("ventes");
    expect(supprimer).not.toHaveBeenCalled();
  });

  it("annuler ferme la confirmation sans rien supprimer", async () => {
    const { creerSuppression } = await charger();
    const supprimer = vi.fn();
    const suppression = creerSuppression<string>(supprimer);
    suppression.demander("ventes");

    suppression.annuler();

    expect(suppression.enAttente()).toBeNull();
    expect(supprimer).not.toHaveBeenCalled();
  });

  it("confirmer supprime une seule fois l'objet demandé, puis ferme", async () => {
    const { creerSuppression } = await charger();
    const supprimer = vi.fn();
    const suppression = creerSuppression<string>(supprimer);
    suppression.demander("ventes");

    await suppression.confirmer();
    await suppression.confirmer();

    expect(supprimer).toHaveBeenCalledTimes(1);
    expect(supprimer).toHaveBeenCalledWith("ventes");
    expect(suppression.enAttente()).toBeNull();
  });

  it("confirmer supprime le dernier objet demandé, pas un précédent", async () => {
    const { creerSuppression } = await charger();
    const supprimer = vi.fn();
    const suppression = creerSuppression<string>(supprimer);
    suppression.demander("ventes");
    suppression.annuler();
    suppression.demander("magasins");

    await suppression.confirmer();

    expect(supprimer.mock.calls).toEqual([["magasins"]]);
  });

  it("confirmer sans demande ne supprime rien", async () => {
    const { creerSuppression } = await charger();
    const supprimer = vi.fn();
    const suppression = creerSuppression<string>(supprimer);

    await suppression.confirmer();

    expect(supprimer).not.toHaveBeenCalled();
  });
});
