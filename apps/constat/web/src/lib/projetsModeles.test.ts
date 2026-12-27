import { afterEach, describe, expect, it, vi } from "vitest";
import {
  definirClient,
  definirModeleProjet,
  definirSensibilite,
  lireUsage,
  listerConnexions,
  listerModeles,
  testerCle,
  type ListeConnexions,
  type ListeModeles,
  type RapportUsage,
} from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

const CATALOGUE: ListeModeles = {
  modeles: [
    {
      id: "openrouter:anthropic/claude-sonnet-5.5",
      nom: "Claude Sonnet 5.5",
      statut: "courant",
      cache: "explicite",
      prix: { entree: 3, sortie: 15, cache_lu: 0.3 },
      capacites_inconnues: false,
      capacites: {
        appel_outils: true,
        choix_outil: true,
        niveaux_raisonnement: ["low", "medium", "high"],
        fenetre: 200000,
        sortie_max: 8192,
      },
      permis: true,
      locale: false,
      raisonnement: { niveau: null, ignore: false },
      fournisseur: { id: "openrouter", nom: "OpenRouter" },
      disponible: true,
    },
  ],
  fichier_utilisateur: "absent",
  defaut: "openrouter:anthropic/claude-sonnet-5.5",
  niveau_raisonnement: null,
  budget_cout_par_fil: null,
  cles: {
    OPENROUTER_API_KEY: { etat: "non_testee", teste_le: null, message: "" },
  },
};

const USAGE: RapportUsage = {
  total: { entree: 380, cache_lu: 620, cache_ecrit: 0, sortie: 150, cout: 0.04, appels: 2 },
  par_jour: {
    "2026-12-06": {
      entree: 380,
      cache_lu: 620,
      cache_ecrit: 0,
      sortie: 150,
      cout: 0.04,
      appels: 2,
    },
  },
  par_modele: {},
  par_projet: {},
  par_support: {},
  part_cache: 0.62,
  estime: true,
};

const CONNEXIONS: ListeConnexions = {
  connexions: [
    {
      nom: "local",
      adresse: "http://localhost:11434/v1",
      variable_cle: null,
      modeles: [{ id: "qwen2.5", nom: "Qwen 2.5", outils: true, fenetre: 32768, sortie_max: null }],
      locale: true,
      cle: "sans_cle",
    },
  ],
  fichier: "lu",
};

describe("modèles, usage et connexions locales (specs 33 et 34)", () => {
  it("appelle lister_modeles sans argument sur le graphe projet", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: CATALOGUE });

    await expect(listerModeles()).resolves.toEqual(CATALOGUE);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lister_modeles" },
    });
  });

  it("appelle definir_modele_projet avec le projet et le modèle (ou chaîne vide pour effacer)", async () => {
    const wait = clientSimule({
      ok: true,
      erreur: null,
      resultat: { projet: "ventes", modele: null },
    });

    await expect(definirModeleProjet("ventes", "")).resolves.toEqual({
      projet: "ventes",
      modele: null,
    });
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "definir_modele_projet", projet: "ventes", modele: "" },
    });
  });

  it("appelle lire_usage avec depuis et jusqu_a", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: USAGE });

    await expect(lireUsage("2026-12-01", "2026-12-07")).resolves.toEqual(USAGE);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lire_usage", depuis: "2026-12-01", jusqu_a: "2026-12-07" },
    });
  });

  it("appelle tester_cle sur le graphe assistant et rend l'état de la clé", async () => {
    const sortie = {
      etat: "prete",
      teste_le: "2026-12-07T00:10:00+00:00",
      message: "Clé acceptée par le fournisseur.",
      rejets: [],
    };
    const wait = clientSimule(sortie);

    await expect(testerCle("OPENROUTER_API_KEY")).resolves.toEqual(sortie);
    expect(wait).toHaveBeenCalledWith(null, "assistant", {
      input: { assistant: "tester_cle", cible: "OPENROUTER_API_KEY" },
    });
  });

  it("convertit une panne serveur de tester_cle en ErreurProjet lisible", async () => {
    const wait = vi.fn().mockRejectedValue(new Error("ECONNREFUSED"));
    definirClient({ runs: { wait } });

    await expect(testerCle("OPENROUTER_API_KEY")).rejects.toThrow(/ne répond pas/);
  });

  it("appelle lister_connexions sans argument sur le graphe projet", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: CONNEXIONS });

    await expect(listerConnexions()).resolves.toEqual(CONNEXIONS);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lister_connexions" },
    });
  });

  it("appelle definir_sensibilite avec le projet et le booléen", async () => {
    const wait = clientSimule({
      ok: true,
      erreur: null,
      resultat: { projet: "paie", sensible: true },
    });

    await expect(definirSensibilite("paie", true)).resolves.toEqual({
      projet: "paie",
      sensible: true,
    });
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "definir_sensibilite", projet: "paie", sensible: true },
    });
  });
});
