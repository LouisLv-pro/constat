// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import type { ComponentType } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { TooltipProvider } from "@/components/ui/tooltip";

// Spec 82 : dans la rubrique Modèles, chaque modèle d'un fournisseur direct montre son prix
// (entrée et sortie, $/M) quand sa fiche le donne, comme ceux d'OpenRouter, avec la mention
// « prix relevé le <date> ».
//
// Forme fixée par ces tests (hypothèse partagée avec `agent/tests/test_spec_82.py`) : un modèle de
// `lister_modeles` dont le prix vient d'une fiche porte `prix_releve` (date ISO `AAAA-MM-JJ`) ;
// un modèle dont le prix vient de l'API (OpenRouter) n'en porte pas. La date s'affiche en
// `17/12/2026`, `17 décembre 2026` (abrégé ou non) ou `2026-12-17`.
// Seul le réseau est simulé : `listerModeles` de `@/lib/projets` rend la liste dictée.

const FLASH = {
  id: "deepseek:deepseek-flash",
  nom: "DeepSeek Flash",
  statut: "courant",
  cache: "automatique",
  prix: { entree: 0.3, sortie: 1.2, cache_lu: 0.006 },
  prix_releve: "2026-12-17",
  capacites_inconnues: false,
  capacites: {
    appel_outils: true,
    choix_outil: null,
    niveaux_raisonnement: ["low", "high", "max"],
    fenetre: 1_000_000,
    sortie_max: 384_000,
  },
  niveaux_reflexion: ["low", "high", "max"],
  reflexion_defaut: "high",
  permis: true,
  locale: false,
  raisonnement: { niveau: null, ignore: false },
  fournisseur: { id: "deepseek", nom: "DeepSeek" },
  disponible: true,
  raison: null,
};

const SONNET_OR = {
  ...FLASH,
  id: "openrouter:anthropic/claude-sonnet-5.5",
  nom: "Claude Sonnet 5.5 (OpenRouter)",
  cache: "explicite",
  prix: { entree: 2, sortie: 10 },
  prix_releve: undefined,
  fournisseur: { id: "openrouter", nom: "OpenRouter" },
};

const LISTE = {
  modeles: [FLASH, SONNET_OR],
  fichier_utilisateur: "lu",
  defaut: FLASH.id,
  niveau_raisonnement: null,
  budget_cout_par_fil: 2,
  cles: {},
  permis_fixes: false,
};

vi.mock("@/lib/projets", async (importOriginal) => {
  const original = await importOriginal<Record<string, unknown>>();
  return { ...original, listerModeles: vi.fn(() => Promise.resolve(LISTE)) };
});

interface PropsRubrique {
  projet: null;
  onChange: () => Promise<void>;
  onOuvrirRubrique?: (id: string) => void;
}

const CHEMIN = "./RubriqueModeles";

async function composant(): Promise<ComponentType<PropsRubrique>> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as {
    RubriqueModeles?: ComponentType<PropsRubrique>;
  };
  if (!module.RubriqueModeles) throw new Error("RubriqueModeles absente");
  return module.RubriqueModeles;
}

async function rendre(): Promise<void> {
  const Rubrique = await composant();
  render(
    <TooltipProvider>
      <Rubrique projet={null} onChange={() => Promise.resolve()} />
    </TooltipProvider>,
  );
  await screen.findAllByText(/DeepSeek Flash/);
}

const DATE = /17\/12\/2026|17 déc(\.|embre)? 2026|2026-12-17/i;

beforeEach(() => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("rubrique Modèles, prix d'un modèle direct", () => {
  // Bug attrapé : « prix inconnu » affiché pour DeepSeek Flash alors que sa fiche donne un prix,
  // ou le prix d'entrée et de sortie inversés.
  it("montre le prix d'entrée et de sortie de DeepSeek Flash", async () => {
    await rendre();

    const texte = document.body.textContent ?? "";
    expect(texte).toMatch(/entrée\s*0,30?\s*\$/);
    expect(texte).toMatch(/sortie\s*1,20?\s*\$/);
  });

  // Bug attrapé : la date de relevé n'est pas affichée : rien ne dit que le prix d'un modèle direct
  // est un relevé à la main, qui peut avoir vieilli.
  it("ajoute la mention « prix relevé le <date> »", async () => {
    await rendre();

    const mentions = screen.getAllByText(/prix relevé le/i);
    expect(mentions).toHaveLength(1);
    expect(mentions[0]?.textContent ?? "").toMatch(DATE);
  });
});
