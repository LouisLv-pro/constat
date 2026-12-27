import { describe, expect, it } from "vitest";

// Spec 34, interface (conversation d'un projet sensible) :
// - l'en-tête affiche « Projet sensible : modèle local seulement » ;
// - le sélecteur de modèle ne propose que les modèles locaux ;
// - sans aucun modèle local, une phrase et un lien vers la rubrique Modèles.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/modeleLocal.ts` :
// - `MARQUEUR_PROJET_SENSIBLE` : « Projet sensible : modèle local seulement » ;
// - `modelesPourSelecteur(modeles, sensible)` : si `sensible` est vrai, garde seulement les
//   modèles dont `locale` vaut `true`, dans leur ordre ; sinon rend toute la liste ;
// - `etatAucunModeleLocal(modeles, sensible)` : si `sensible` est vrai et qu'aucun modèle local
//   n'est disponible, rend `{ phrase, rubrique: "modeles" }` ; sinon `null`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface ModeleSelecteur {
  id: string;
  nom: string;
  locale?: boolean;
  capacites_inconnues?: boolean;
  capacites?: { appel_outils?: boolean };
}

interface EtatAucunLocal {
  phrase: string;
  rubrique: string;
}

interface ModuleModeleLocal {
  MARQUEUR_PROJET_SENSIBLE: string;
  modelesPourSelecteur: <M extends ModeleSelecteur>(modeles: M[], sensible: boolean) => M[];
  etatAucunModeleLocal: (modeles: ModeleSelecteur[], sensible: boolean) => EtatAucunLocal | null;
}

const CHEMIN = "./modeleLocal";

async function charger(): Promise<ModuleModeleLocal> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleModeleLocal>;
  return module as ModuleModeleLocal;
}

const MODELES: ModeleSelecteur[] = [
  {
    id: "openrouter:anthropic/claude-sonnet-5.5",
    nom: "Claude Sonnet 5.5",
    locale: false,
    capacites: { appel_outils: true },
  },
  {
    id: "deepseek:deepseek-chat",
    nom: "DeepSeek Chat",
    capacites: { appel_outils: true },
  },
  {
    id: "local:qwen2.5",
    nom: "Qwen 2.5 (local)",
    locale: true,
    capacites: { appel_outils: true },
  },
  {
    id: "distant:llama-3",
    nom: "Llama distant",
    locale: false,
    capacites: { appel_outils: true },
  },
  {
    id: "local:gemma-chat",
    nom: "Gemma sans outils",
    locale: true,
    capacites: { appel_outils: false },
  },
];

describe("MARQUEUR_PROJET_SENSIBLE", () => {
  // Bug attrapé : texte de l'en-tête modifié ou absent sur une conversation de projet sensible.
  it("vaut la phrase exacte de la spec", async () => {
    const { MARQUEUR_PROJET_SENSIBLE } = await charger();

    expect(MARQUEUR_PROJET_SENSIBLE).toBe("Projet sensible : modèle local seulement");
  });
});

describe("modelesPourSelecteur", () => {
  // Bug attrapé : un modèle OpenRouter, DeepSeek ou d'une connexion distante (ou sans `locale`)
  // reste proposé dans le sélecteur d'un projet sensible.
  it("ne liste que les modèles locaux dans un projet sensible, dans l'ordre", async () => {
    const { modelesPourSelecteur } = await charger();

    const retenus = modelesPourSelecteur(MODELES, true);

    expect(retenus.map((m) => m.id)).toEqual(["local:qwen2.5", "local:gemma-chat"]);
  });

  // Bug attrapé (cas voisin) : le filtre local s'applique aussi aux projets non sensibles et
  // cache les modèles OpenRouter et DeepSeek.
  it("garde tous les modèles dans un projet non sensible", async () => {
    const { modelesPourSelecteur } = await charger();

    const retenus = modelesPourSelecteur(MODELES, false);

    expect(retenus.map((m) => m.id)).toEqual(MODELES.map((m) => m.id));
  });

  // Bug attrapé : un modèle sans champ `locale` est pris pour local par défaut.
  it("écarte un modèle dont le champ locale est absent", async () => {
    const { modelesPourSelecteur } = await charger();
    const sansChamp: ModeleSelecteur[] = [
      { id: "openrouter:essai/a", nom: "Sans champ" },
      { id: "local:qwen2.5", nom: "Local", locale: true },
    ];

    expect(modelesPourSelecteur(sansChamp, true).map((m) => m.id)).toEqual(["local:qwen2.5"]);
  });
});

describe("etatAucunModeleLocal", () => {
  // Bug attrapé : dans un projet sensible sans modèle local, le sélecteur est vide sans explication
  // ni lien vers la rubrique des Paramètres où connecter un fournisseur local. Spec 73 : ce lien
  // mène désormais à Fournisseurs (avant : Modèles).
  it("rend une phrase et un lien vers la rubrique fournisseurs quand aucun modèle local n'existe", async () => {
    const { etatAucunModeleLocal } = await charger();
    const distants = MODELES.filter((m) => !m.locale);

    const etat = etatAucunModeleLocal(distants, true);

    expect(etat).not.toBeNull();
    expect(etat?.phrase.trim()).not.toBe("");
    expect(etat?.rubrique).toBe("fournisseurs");
  });

  // Bug attrapé : le message « aucun modèle local » s'affiche encore alors qu'un modèle local
  // existe ou que le projet n'est pas sensible.
  it("ne rend rien s'il existe un modèle local ou si le projet n'est pas sensible", async () => {
    const { etatAucunModeleLocal } = await charger();
    const distants = MODELES.filter((m) => !m.locale);

    expect(etatAucunModeleLocal(MODELES, true)).toBeNull();
    expect(etatAucunModeleLocal(distants, false)).toBeNull();
  });
});
