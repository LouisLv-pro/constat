import { describe, expect, it } from "vitest";
import type { EtatDefaut, ListeModeles, ModeleCatalogue } from "@/lib/projets";
import { raisonAssistant } from "./modeleDefaut";

// Spec 94 : un assistant n'est désactivé que s'il emploie le modèle par défaut. Le serveur emploie
// celui du projet pour `relire`, et pour tous dans un projet sensible (`assistant.py`).

const LOCAL = {
  id: "ollama:qwen",
  nom: "Qwen local",
  locale: true,
  disponible: true,
} as ModeleCatalogue;

function catalogue(etat: EtatDefaut["etat"], modeles: ModeleCatalogue[] = []): ListeModeles {
  return {
    modeles,
    fichier_utilisateur: "absent",
    defaut: "openrouter:anthropic/claude-sonnet-5.5",
    defaut_etat: { etat, raison: null, fixe: false },
    niveau_raisonnement: null,
    budget_cout_par_fil: null,
    cles: {},
  };
}

describe("raisonAssistant", () => {
  // Bug attrapé : un assistant lancé sans modèle échoue sur une erreur de clé ; ou il reste
  // désactivé une fois le modèle choisi.
  it("désactive les trois assistants tant que le modèle par défaut reste à choisir", () => {
    for (const assistant of ["documenter", "marque", "relire"] as const) {
      expect(raisonAssistant(assistant, catalogue("a_choisir"), {}), assistant).toMatch(/modèle/i);
      expect(raisonAssistant(assistant, catalogue("pret"), {}), assistant).toBeNull();
      expect(raisonAssistant(assistant, null, {}), assistant).toBeNull();
    }
  });

  // Bug attrapé : la relecture bloquée alors que le projet a son modèle ; ou « documenter »
  // permis à tort, le serveur y emploie le modèle par défaut.
  it("le modèle du projet suffit à relire, pas à documenter ni à la marque", () => {
    const projet = { modele: "anthropic:claude-opus-5-5" };
    expect(raisonAssistant("relire", catalogue("a_choisir"), projet)).toBeNull();
    expect(raisonAssistant("documenter", catalogue("a_choisir"), projet)).not.toBeNull();
    expect(raisonAssistant("marque", catalogue("a_choisir"), projet)).not.toBeNull();
  });

  // Bug attrapé : un projet sensible bloqué malgré son modèle local ; ou, sans modèle local, une
  // raison qui contredit le message de la spec 34.
  it("projet sensible : son modèle suffit, et sans modèle local la spec 34 répond seule", () => {
    const avecLocal = catalogue("a_choisir", [LOCAL]);
    const sensible = { sensible: true, modele: LOCAL.id };
    expect(raisonAssistant("documenter", avecLocal, sensible)).toBeNull();
    expect(raisonAssistant("documenter", avecLocal, { sensible: true })).not.toBeNull();
    expect(raisonAssistant("documenter", catalogue("a_choisir"), { sensible: true })).toBeNull();
  });
});
