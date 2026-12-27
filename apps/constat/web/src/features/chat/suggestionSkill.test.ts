import { describe, expect, it, vi } from "vitest";

// Spec 42 (interface) : en mode `actif`, la décision `skill` propose une puce « Utiliser /nom ? »,
// jamais chargée d'office et qui n'insère rien sans clic.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur
// `features/chat/suggestionSkill.ts` :
// - `puceSkill(decision, skillsActifs, skillCourant?)` : `{ nom, libelle }` avec
//   `libelle === "Utiliser /<nom> ?"`, ou `null` si `decision` est absente, si son `mode` ne vaut
//   pas `"actif"`, si `reponse` vaut `"aucun"` ou n'est pas dans `skillsActifs`, ou si
//   `skillCourant === decision.reponse` ;
// - `appliquerPuceSkill(saisie, nom)` : le texte de la saisie après clic sur la puce (`/<nom> `
//   placé en tête, sans doubler la commande si elle y est déjà) ;
// - `creerActionPuceSkill(decision, skillsActifs, inserer, skillCourant?)` :
//   `{ puce, cliquer }` ; sa création n'appelle jamais `inserer`, et `cliquer()` appelle
//   `inserer(puce.nom)` seulement quand `puce` existe.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type ModeDecision = "coupe" | "ombre" | "actif";

interface DecisionSkill {
  mode: ModeDecision;
  reponse: string;
  probabilite: number;
}

interface PuceSkill {
  nom: string;
  libelle: string;
}

interface ActionPuceSkill {
  puce: PuceSkill | null;
  cliquer: () => void;
}

interface ModuleSuggestionSkill {
  puceSkill: (
    decision: DecisionSkill | null | undefined,
    skillsActifs: readonly string[],
    skillCourant?: string | null,
  ) => PuceSkill | null;
  appliquerPuceSkill: (saisie: string, nom: string) => string;
  creerActionPuceSkill: (
    decision: DecisionSkill | null | undefined,
    skillsActifs: readonly string[],
    inserer: (nom: string) => void,
    skillCourant?: string | null,
  ) => ActionPuceSkill;
}

const CHEMIN = "./suggestionSkill";

async function charger(): Promise<ModuleSuggestionSkill> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleSuggestionSkill>;
  return module as ModuleSuggestionSkill;
}

const SKILLS_ACTIFS = ["bilan", "comparer", "ecarts", "synthese"] as const;

describe("puceSkill", () => {
  // Bug attrapé : la puce n'affiche pas le texte exact « Utiliser /nom ? » en mode `actif`.
  it("affiche la puce « Utiliser /nom ? » en mode actif pour un skill actif", async () => {
    const { puceSkill } = await charger();

    const puce = puceSkill({ mode: "actif", reponse: "bilan", probabilite: 0.91 }, SKILLS_ACTIFS);

    expect(puce).toEqual({ nom: "bilan", libelle: "Utiliser /bilan ?" });
  });

  // Bug attrapé : la puce apparaît déjà en mode `ombre` ou `coupe`.
  it.each<ModeDecision>(["ombre", "coupe"])("n'apparaît jamais en mode %s", async (mode) => {
    const { puceSkill } = await charger();

    expect(puceSkill({ mode, reponse: "bilan", probabilite: 0.99 }, SKILLS_ACTIFS)).toBeNull();
  });

  // Bug attrapé : « Utiliser /aucun ? » proposé quand Jev répond « aucun ».
  it("ne propose rien quand Jev répond « aucun » ou sans décision", async () => {
    const { puceSkill } = await charger();

    expect(
      puceSkill({ mode: "actif", reponse: "aucun", probabilite: 0.9 }, SKILLS_ACTIFS),
    ).toBeNull();
    expect(puceSkill(null, SKILLS_ACTIFS)).toBeNull();
    expect(puceSkill(undefined, SKILLS_ACTIFS)).toBeNull();
  });

  // Bug attrapé : un skill désactivé ou inconnu est proposé et provoquerait un refus « Skill inconnu ».
  it("ne propose pas un skill absent des skills actifs", async () => {
    const { puceSkill } = await charger();

    expect(
      puceSkill({ mode: "actif", reponse: "bilan", probabilite: 0.95 }, ["comparer", "ecarts"]),
    ).toBeNull();
  });

  // Bug attrapé : la puce propose le skill que l'utilisateur vient déjà d'appeler par `/bilan`.
  it("ne propose pas un skill déjà appelé dans le tour", async () => {
    const { puceSkill } = await charger();

    expect(
      puceSkill({ mode: "actif", reponse: "bilan", probabilite: 0.95 }, SKILLS_ACTIFS, "bilan"),
    ).toBeNull();
  });
});

describe("appliquerPuceSkill", () => {
  // Bug attrapé : cliquer la puce efface ce que l'utilisateur a déjà tapé, ou oublie l'espace.
  it("insère `/nom ` en tête de la saisie", async () => {
    const { appliquerPuceSkill } = await charger();

    expect(appliquerPuceSkill("", "bilan")).toBe("/bilan ");
    expect(appliquerPuceSkill("mars 2026", "bilan")).toBe("/bilan mars 2026");
  });

  // Bug attrapé : un second clic double `/bilan /bilan `.
  it("ne double pas la commande si la saisie commence déjà par `/nom `", async () => {
    const { appliquerPuceSkill } = await charger();

    expect(appliquerPuceSkill("/bilan mars 2026", "bilan")).toBe("/bilan mars 2026");
  });
});

describe("creerActionPuceSkill", () => {
  // Bug attrapé : la suggestion insère automatiquement `/nom ` à l'arrivée de la décision, sans clic.
  it("n'insère rien sans clic, puis insère le nom du skill au clic", async () => {
    const { creerActionPuceSkill } = await charger();
    const inserer = vi.fn();

    const action = creerActionPuceSkill(
      { mode: "actif", reponse: "bilan", probabilite: 0.92 },
      SKILLS_ACTIFS,
      inserer,
    );

    expect(action.puce).toEqual({ nom: "bilan", libelle: "Utiliser /bilan ?" });
    expect(inserer).not.toHaveBeenCalled();

    action.cliquer();

    expect(inserer).toHaveBeenCalledTimes(1);
    expect(inserer).toHaveBeenCalledWith("bilan");
  });

  // Bug attrapé : un appel à `cliquer()` en mode `ombre` insère quand même la commande.
  it("n'insère rien au clic quand aucune puce n'est active", async () => {
    const { creerActionPuceSkill } = await charger();
    const inserer = vi.fn();

    const action = creerActionPuceSkill(
      { mode: "ombre", reponse: "bilan", probabilite: 0.95 },
      SKILLS_ACTIFS,
      inserer,
    );
    action.cliquer();

    expect(action.puce).toBeNull();
    expect(inserer).not.toHaveBeenCalled();
  });
});
