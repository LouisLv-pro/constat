import { describe, expect, it } from "vitest";
import { ErreurProjet } from "@/lib/projets";

// Spec 09, fin de « État d'interface en un seul endroit » : le dernier projet n'est plus oublié
// quand l'agent ne répond pas au démarrage ; il n'est retiré que si l'agent répond que le projet
// n'existe pas.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur
// `features/projets/projetInconnu.ts` : `projetInexistant(erreur: unknown): boolean`, vrai pour
// la réponse de l'agent « Projet inconnu : <id>. » (`ErreurProjet`), faux pour tout le reste.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface ModuleProjetInconnu {
  projetInexistant: (erreur: unknown) => boolean;
}

const CHEMIN = "./projetInconnu";

async function charger(): Promise<ModuleProjetInconnu> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleProjetInconnu;
}

describe("projetInexistant", () => {
  // Bug attrapé : un projet réellement supprimé reste le « dernier projet » et se rouvre en erreur
  // à chaque démarrage.
  it("est vrai quand l'agent répond que le projet est inconnu", async () => {
    const { projetInexistant } = await charger();

    expect(projetInexistant(new ErreurProjet("Projet inconnu : ventes."))).toBe(true);
  });

  // Bug attrapé : constat de la spec, l'agent qui ne répond pas au démarrage fait oublier le
  // dernier projet (l'utilisateur doit le rechercher).
  it("est faux quand l'agent ne répond pas", async () => {
    const { projetInexistant } = await charger();

    expect(
      projetInexistant(
        new ErreurProjet(
          "Le serveur de l'agent ne répond pas. Vérifie qu'il tourne sur http://localhost:2024.",
        ),
      ),
    ).toBe(false);
  });

  // Bug attrapé : toute erreur du serveur (réponse inattendue, action refusée) efface le projet.
  it("est faux pour une autre réponse de l'agent", async () => {
    const { projetInexistant } = await charger();

    expect(projetInexistant(new ErreurProjet("Réponse inattendue du serveur de l'agent."))).toBe(
      false,
    );
    expect(projetInexistant(new ErreurProjet("Action refusée."))).toBe(false);
  });

  // Bug attrapé : une valeur qui n'est pas une erreur (chaîne, null) fait lever la fonction.
  it("est faux pour une valeur qui n'est pas une erreur", async () => {
    const { projetInexistant } = await charger();

    expect(projetInexistant(null)).toBe(false);
    expect(projetInexistant(undefined)).toBe(false);
    expect(projetInexistant("Projet inconnu : ventes.")).toBe(false);
  });
});
