import { describe, expect, it, vi } from "vitest";
import { IDS_RUBRIQUES } from "./rubriques";

// Spec 34, interface (Paramètres, groupe « Projet », rubrique Confidentialité) :
// - interrupteur « Projet sensible » ;
// - liste de ce qui sort du poste pour ce projet, lue dans la configuration : fournisseur du modèle
//   retenu, LangSmith (avec les champs masqués), Jev ;
// - repasser un projet de sensible à non sensible demande une confirmation qui dit ce qui sortira
//   du poste.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur
// `features/parametres/confidentialite.ts` :
// - `sortiesDuPoste(configuration)` : rend la liste `{ service, detail }[]` de ce qui sort du
//   poste hors mode sensible :
//   - modèle non local (`locale: false`) : une entrée qui nomme le fournisseur ;
//   - LangSmith actif : une entrée qui nomme « LangSmith » et les champs masqués ;
//   - Jev actif : une entrée qui nomme « Jev » ;
//   rien pour un modèle local ni pour un service inactif ;
// - `creerBasculeSensibilite(appliquer)` : `{ demander(actuel, cible, sorties), annuler(),
//   confirmer(), enAttente() }`.
//   Passer en sensible (`false -> true`) applique tout de suite sans confirmation.
//   Passer en non sensible (`true -> false`) n'applique rien encore et pose `enAttente()` avec
//   `{ titre, texte, sorties }` ; `confirmer()` appelle `appliquer(false)` une seule fois et
//   ferme ; `annuler()` ferme sans rien appeler. Même valeur : ne fait rien.
// L'id de rubrique `confidentialite` est ajouté à `IDS_RUBRIQUES` (`rubriques.ts`).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface ConfigurationSorties {
  modele: {
    id: string;
    nom: string;
    fournisseur: string;
    locale: boolean;
  };
  langsmith: {
    actif: boolean;
    champsMasques: string[];
  };
  jev: {
    actif: boolean;
  };
}

interface SortiePoste {
  service: string;
  detail: string;
}

interface AttenteConfirmation {
  titre: string;
  texte: string;
  sorties: SortiePoste[];
}

interface BasculeSensibilite {
  demander: (actuel: boolean, cible: boolean, sorties: SortiePoste[]) => void;
  annuler: () => void;
  confirmer: () => void;
  enAttente: () => AttenteConfirmation | null;
}

interface ModuleConfidentialite {
  sortiesDuPoste: (configuration: ConfigurationSorties) => SortiePoste[];
  creerBasculeSensibilite: (appliquer: (sensible: boolean) => void) => BasculeSensibilite;
}

const CHEMIN = "./confidentialite";

async function charger(): Promise<ModuleConfidentialite> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleConfidentialite>;
  return module as ModuleConfidentialite;
}

const CONFIG_COMPLETE: ConfigurationSorties = {
  modele: {
    id: "openrouter:anthropic/claude-sonnet-5.5",
    nom: "Claude Sonnet 5.5",
    fournisseur: "OpenRouter",
    locale: false,
  },
  langsmith: {
    actif: true,
    champsMasques: ["contenu_b64", "html"],
  },
  jev: {
    actif: true,
  },
};

describe("sortiesDuPoste", () => {
  // Bug attrapé : un des trois flux sortants (fournisseur du modèle, LangSmith avec ses champs
  // masqués, Jev) manque dans la rubrique Confidentialité et la boîte de confirmation.
  it("liste le fournisseur du modèle, LangSmith avec les champs masqués et Jev quand ils sont actifs", async () => {
    const { sortiesDuPoste } = await charger();

    const sorties = sortiesDuPoste(CONFIG_COMPLETE);

    expect(sorties).toHaveLength(3);
    const textes = sorties.map((s) => `${s.service} : ${s.detail}`);
    expect(textes.some((t) => t.includes("OpenRouter"))).toBe(true);
    const entreeLangSmith = sorties.find((s) => /langsmith/i.test(s.service));
    expect(entreeLangSmith).toBeDefined();
    expect(entreeLangSmith?.detail).toContain("contenu_b64");
    expect(entreeLangSmith?.detail).toContain("html");
    expect(sorties.some((s) => /jev/i.test(s.service))).toBe(true);
  });

  // Bug attrapé : la spec 114 envoie des notes du projet à Jev sans que la rubrique le dise.
  it("dit que Jev lit des notes et des événements du projet", async () => {
    const { sortiesDuPoste } = await charger();

    const jev = sortiesDuPoste(CONFIG_COMPLETE).find((s) => s.service === "Jev");

    expect(jev?.detail).toContain("des notes et des événements du projet");
  });

  // Bug attrapé : un modèle local ou un service coupé (LangSmith, Jev) est quand même listé
  // comme sortant du poste.
  it("omet le modèle local et les services inactifs", async () => {
    const { sortiesDuPoste } = await charger();

    const sorties = sortiesDuPoste({
      modele: {
        id: "local:qwen2.5",
        nom: "Qwen 2.5",
        fournisseur: "local",
        locale: true,
      },
      langsmith: { actif: false, champsMasques: ["contenu_b64", "html"] },
      jev: { actif: false },
    });

    expect(sorties).toEqual([]);
  });
});

describe("creerBasculeSensibilite", () => {
  // Bug attrapé : repasser un projet de sensible à non sensible s'applique tout de suite sans
  // prévenir l'utilisateur de ce qui sortira du poste.
  it("demande confirmation en repassant en non sensible et liste ce qui sortira", async () => {
    const { creerBasculeSensibilite, sortiesDuPoste } = await charger();
    const appliquer = vi.fn();
    const bascule = creerBasculeSensibilite(appliquer);
    const sorties = sortiesDuPoste(CONFIG_COMPLETE);

    bascule.demander(true, false, sorties);

    expect(appliquer).not.toHaveBeenCalled();
    const attente = bascule.enAttente();
    expect(attente).not.toBeNull();
    expect(attente?.titre.trim()).not.toBe("");
    expect(attente?.texte.trim()).not.toBe("");
    expect(attente?.sorties).toEqual(sorties);
  });

  // Bug attrapé : la confirmation applique deux fois ou laisse la boîte ouverte.
  it("confirmer applique une seule fois le passage en non sensible puis ferme", async () => {
    const { creerBasculeSensibilite, sortiesDuPoste } = await charger();
    const appliquer = vi.fn();
    const bascule = creerBasculeSensibilite(appliquer);
    bascule.demander(true, false, sortiesDuPoste(CONFIG_COMPLETE));

    bascule.confirmer();
    bascule.confirmer();

    expect(appliquer).toHaveBeenCalledTimes(1);
    expect(appliquer).toHaveBeenCalledWith(false);
    expect(bascule.enAttente()).toBeNull();
  });

  // Bug attrapé : annuler la boîte désactive quand même le mode sensible.
  it("annuler ne change rien et ferme la confirmation", async () => {
    const { creerBasculeSensibilite, sortiesDuPoste } = await charger();
    const appliquer = vi.fn();
    const bascule = creerBasculeSensibilite(appliquer);
    bascule.demander(true, false, sortiesDuPoste(CONFIG_COMPLETE));

    bascule.annuler();
    bascule.confirmer();

    expect(appliquer).not.toHaveBeenCalled();
    expect(bascule.enAttente()).toBeNull();
  });

  // Bug attrapé (cas voisin) : marquer un projet sensible demande une confirmation inutile au
  // lieu de s'appliquer tout de suite.
  it("passer en sensible s'applique tout de suite sans confirmation", async () => {
    const { creerBasculeSensibilite } = await charger();
    const appliquer = vi.fn();
    const bascule = creerBasculeSensibilite(appliquer);

    bascule.demander(false, true, []);

    expect(appliquer).toHaveBeenCalledTimes(1);
    expect(appliquer).toHaveBeenCalledWith(true);
    expect(bascule.enAttente()).toBeNull();
  });

  // Bug attrapé : redemander l'état déjà actif ouvre la boîte ou déclenche un appel inutile.
  it("ne fait rien quand l'état demandé est déjà celui du projet", async () => {
    const { creerBasculeSensibilite } = await charger();
    const appliquer = vi.fn();
    const bascule = creerBasculeSensibilite(appliquer);

    bascule.demander(true, true, []);
    bascule.demander(false, false, []);

    expect(appliquer).not.toHaveBeenCalled();
    expect(bascule.enAttente()).toBeNull();
  });
});

describe("rubrique Confidentialité dans IDS_RUBRIQUES", () => {
  // Bug attrapé : la rubrique Confidentialité manque dans `IDS_RUBRIQUES` (groupe Projet) :
  // impossible d'y pointer par un lien direct.
  it("déclare confidentialite dans le groupe Projet avant general", () => {
    const ids: readonly string[] = IDS_RUBRIQUES;

    expect(ids).toContain("confidentialite");
    expect(ids.indexOf("confidentialite")).toBeLessThan(ids.indexOf("general"));
  });
});
