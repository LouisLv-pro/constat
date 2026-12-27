// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";
import type { ListeModeles, ModeleCatalogue } from "@/lib/projets";
import { SelecteurModele } from "./ChoixModele";

// Spec 94 : le sélecteur de la conversation ne nomme plus la valeur de repli comme un choix, et
// mène au réglage du modèle par défaut.

interface DefautEtat {
  etat: "pret" | "a_choisir" | "indisponible" | "aucun_modele" | "aucun_fournisseur";
  raison: string | null;
  fixe: boolean;
}

type CatalogueTest = ListeModeles & { defaut_etat?: DefautEtat };

function modele(
  id: string,
  nom: string,
  fournisseur: { id: string; nom: string },
  plus: Partial<ModeleCatalogue> = {},
): ModeleCatalogue {
  return {
    id,
    nom,
    statut: "courant",
    cache: "aucun",
    prix: { entree: 3, sortie: 15 },
    capacites_inconnues: false,
    capacites: {
      appel_outils: true,
      choix_outil: true,
      niveaux_raisonnement: [],
      fenetre: null,
      sortie_max: null,
    },
    permis: true,
    locale: false,
    raisonnement: { niveau: null, ignore: false },
    fournisseur,
    disponible: true,
    raison: null,
    ...plus,
  };
}

const SONNET = modele("openrouter:anthropic/claude-sonnet-5.5", "Claude Sonnet 5.5", {
  id: "openrouter",
  nom: "OpenRouter",
});
const OPUS = modele("anthropic:claude-opus-5-5", "Opus 5.5", { id: "anthropic", nom: "Anthropic" });
const A_CHOISIR: DefautEtat = { etat: "a_choisir", raison: null, fixe: false };

function catalogue(
  modeles: ModeleCatalogue[],
  defaut: string,
  defaut_etat?: DefautEtat,
): CatalogueTest {
  return {
    modeles,
    fichier_utilisateur: "absent",
    defaut,
    niveau_raisonnement: null,
    budget_cout_par_fil: null,
    cles: {},
    ...(defaut_etat ? { defaut_etat } : {}),
  };
}

function monter(liste: CatalogueTest, modeleFil: string | null = null) {
  const onOuvrirParametres = vi.fn<(rubrique: string, cible?: unknown) => void>();
  render(
    <TooltipProvider>
      <SelecteurModele
        catalogue={liste}
        sensible={false}
        modeleAgent={null}
        modeleFil={modeleFil}
        modeleProjet={null}
        nombreMessages={0}
        onChoisir={vi.fn()}
        onOuvrirParametres={onOuvrirParametres}
      />
    </TooltipProvider>,
  );
  return { onOuvrirParametres, declencheur: screen.getByRole("button", { name: /^Modèle/ }) };
}

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
  Element.prototype.scrollIntoView = vi.fn();
  Element.prototype.hasPointerCapture = vi.fn(() => false);
  Element.prototype.releasePointerCapture = vi.fn();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("SelecteurModele, modèle par défaut à choisir", () => {
  // Bug attrapé : le déclencheur affiche « Claude Sonnet 5.5 », que personne n'a choisi.
  it("dit « Modèle à choisir » au lieu de nommer la valeur de repli", () => {
    const { declencheur } = monter(catalogue([SONNET, OPUS], SONNET.id, A_CHOISIR));

    expect(declencheur.getAttribute("aria-label")).toBe("Modèle : à choisir");
    expect(declencheur.textContent).toBe("Modèle à choisir");
  });

  // Bug attrapé : « à choisir » affiché alors que la conversation a son modèle ; ou « Aucun
  // modèle » (spec 73) remplacé par « à choisir » quand il n'y a rien à choisir.
  it("nomme le modèle du fil, et garde « Aucun modèle » sans modèle utilisable", () => {
    const duFil = monter(catalogue([SONNET, OPUS], SONNET.id, A_CHOISIR), OPUS.id);
    expect(duFil.declencheur.textContent).toBe("Opus 5.5");
    cleanup();

    const coupe = { disponible: false, permis: false, raison: "clé absente" };
    const vide = catalogue([{ ...SONNET, ...coupe }], SONNET.id, {
      etat: "aucun_fournisseur",
      raison: null,
      fixe: false,
    });
    expect(monter(vide).declencheur.textContent).toBe("Aucun modèle");
  });

  // Bug attrapé : le menu dit « Aucun fournisseur connecté » alors que la carte, au-dessus, demande
  // d'activer un modèle.
  it("fournisseur connecté sans modèle actif : le menu propose d'activer un modèle", async () => {
    const user = userEvent.setup();
    const inactif = { disponible: false, permis: false, raison: "modèle désactivé" };
    const vide = catalogue([{ ...OPUS, ...inactif }], SONNET.id, {
      etat: "aucun_modele",
      raison: null,
      fixe: false,
    });
    const { declencheur, onOuvrirParametres } = monter(vide);

    await user.click(declencheur);
    expect(screen.queryByText("Aucun fournisseur connecté.")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Activer un modèle" }));

    expect(onOuvrirParametres.mock.calls[0]?.[0]).toBe("fournisseurs");
  });

  // Bug attrapé : le lien absent, ou il ouvre la rubrique Fournisseurs ou Modèles au lieu de
  // Général, où est le réglage.
  it("« Changer le modèle par défaut », au pied du menu, ouvre Général", async () => {
    const user = userEvent.setup();
    const pret: DefautEtat = { etat: "pret", raison: null, fixe: false };
    const { declencheur, onOuvrirParametres } = monter(catalogue([SONNET, OPUS], OPUS.id, pret));

    await user.click(declencheur);
    await user.click(screen.getByRole("button", { name: "Changer le modèle par défaut" }));

    expect(onOuvrirParametres).toHaveBeenCalledTimes(1);
    expect(onOuvrirParametres.mock.calls[0]?.[0]).toBe("general");
    expect(onOuvrirParametres.mock.calls[0]?.[1]).toBeUndefined();
  });
});
