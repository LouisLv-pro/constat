import { describe, expect, it } from "vitest";

// Spec 61 : sélecteur « Réflexion » de la zone de saisie. Sans DOM de test, sa logique est
// éprouvée par un module pur, chargé à l'exécution : tant qu'il manque, chaque test échoue, pas
// la compilation.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/reflexion.ts` :
// - `libelleReflexion(niveau)` : `null` -> « Auto », `low` -> « Légère », `medium` -> « Moyenne »,
//   `high` -> « Poussée », `xhigh` -> « Très poussée », `max` -> « Maximale ».
// - `menuReflexion(niveaux, defaut, courant)` : `niveaux` sont ceux du modèle retenu (liste de
//   `lister_modeles`), `defaut` le défaut du fournisseur (`reflexion_defaut`, ou `null`),
//   `courant` le niveau de la conversation (`null` pour « Auto »). Rend `null` quand le modèle n'a
//   aucun niveau (sélecteur absent), sinon les lignes du menu `{valeur, libelle, mention, coche}` :
//   « Auto » d'abord (`valeur: null`, mention « défaut du fournisseur », libellé « Auto (Moyenne) »
//   quand le défaut est connu), puis les niveaux du modèle dans l'ordre de `low` à `max`, sans
//   valeur hors des cinq niveaux ; `mention` vaut `null` hors « Auto » ; `coche` marque le courant.
// - `boutonReflexion({courant, agent})` : `agent` est le niveau fixé par l'agent choisi, ou
//   `null`. Rend `{libelle, nomAccessible, verrouille, raison}` : le niveau affiché est celui de
//   l'agent s'il en fixe un, et le menu est alors verrouillé avec une raison qui parle de l'agent ;
//   sinon le niveau de la conversation, `verrouille: false`, `raison: null`.
// - `niveauApresChangement({courant, niveaux, memorise})` : niveau de la conversation après un
//   changement de modèle. `niveaux` : ceux du nouveau modèle ; `memorise` : le dernier niveau
//   gardé pour ce modèle sur le poste, ou `null`.
// - `champRaisonnement(niveau)` : ce que l'envoi d'un message ajoute à l'entrée du graphe :
//   `{raisonnement: niveau}`, et `{raisonnement: null}` pour « Auto » (clé présente : l'état du
//   fil garde sinon le niveau du message d'avant, comme `agent_utilisateur`).

type Niveau = "low" | "medium" | "high" | "xhigh" | "max";

interface OptionReflexion {
  valeur: string | null;
  libelle: string;
  mention: string | null;
  coche: boolean;
}

interface BoutonReflexion {
  libelle: string;
  nomAccessible: string;
  verrouille: boolean;
  raison: string | null;
}

interface ModuleReflexion {
  libelleReflexion: (niveau: string | null) => string;
  menuReflexion: (
    niveaux: readonly string[],
    defaut: string | null,
    courant: string | null,
  ) => OptionReflexion[] | null;
  boutonReflexion: (etat: { courant: string | null; agent: string | null }) => BoutonReflexion;
  niveauApresChangement: (changement: {
    courant: string | null;
    niveaux: readonly string[];
    memorise: string | null;
  }) => string | null;
  champRaisonnement: (niveau: string | null) => { raisonnement: string | null };
}

const CHEMIN = "./reflexion";

async function charger(): Promise<ModuleReflexion> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleReflexion>;
  for (const nom of [
    "libelleReflexion",
    "menuReflexion",
    "boutonReflexion",
    "niveauApresChangement",
    "champRaisonnement",
  ] as const) {
    expect(typeof module[nom], nom).toBe("function");
  }
  return module as ModuleReflexion;
}

const CINQ: Niveau[] = ["low", "medium", "high", "xhigh", "max"];

describe("libellés des niveaux", () => {
  // Bug attrapé : un libellé inversé (« Poussée » pour `xhigh`), la valeur brute affichée
  // (`xhigh`), ou « Auto » rendu vide.
  it("donne Auto et les cinq libellés de la spec", async () => {
    const { libelleReflexion } = await charger();

    expect([null, ...CINQ].map(libelleReflexion)).toEqual([
      "Auto",
      "Légère",
      "Moyenne",
      "Poussée",
      "Très poussée",
      "Maximale",
    ]);
  });
});

describe("menu du sélecteur « Réflexion »", () => {
  // Bug attrapé : « Auto » oublié ou placé en dernier, niveaux affichés en valeurs brutes, ou
  // « Auto » sans la mention du défaut du fournisseur.
  it("liste Auto puis les niveaux du modèle dans l'ordre, avec leurs libellés", async () => {
    const { menuReflexion } = await charger();

    const menu = menuReflexion(CINQ, null, null);

    expect(menu?.map((o) => [o.valeur, o.libelle])).toEqual([
      [null, "Auto"],
      ["low", "Légère"],
      ["medium", "Moyenne"],
      ["high", "Poussée"],
      ["xhigh", "Très poussée"],
      ["max", "Maximale"],
    ]);
    expect(menu?.[0]?.mention).toBe("défaut du fournisseur");
    expect(menu?.slice(1).every((o) => o.mention === null)).toBe(true);
  });

  // Bug attrapé : le menu propose les cinq niveaux à tout modèle (un niveau non déclaré part et
  // sera ignoré), ou garde l'ordre d'un `modeles.json` écrit à la main.
  it("ne propose que les niveaux du modèle, rangés de Légère à Maximale", async () => {
    const { menuReflexion } = await charger();

    const menu = menuReflexion(["max", "low", "high"], null, null);

    expect(menu?.map((o) => o.valeur)).toEqual([null, "low", "high", "max"]);
  });

  // Bug attrapé : une valeur hors des cinq niveaux lue dans un profil (`minimal`, `none`) est
  // proposée, puis refusée par le serveur au message suivant.
  it("écarte une valeur hors des cinq niveaux", async () => {
    const { menuReflexion } = await charger();

    const menu = menuReflexion(["minimal", "low", "medium", "high", "none"], null, null);

    expect(menu?.map((o) => o.valeur)).toEqual([null, "low", "medium", "high"]);
  });

  // Bug attrapé : un sélecteur avec « Auto » seul s'affiche pour DeepSeek Chat, qui n'a aucun
  // niveau.
  it("est absent pour un modèle sans niveau", async () => {
    const { menuReflexion } = await charger();

    expect(menuReflexion([], null, null)).toBeNull();
    expect(menuReflexion([], "medium", "high")).toBeNull();
  });

  // Bug attrapé : la coche reste sur « Auto », ou coche deux lignes.
  it("coche le niveau courant et lui seul", async () => {
    const { menuReflexion } = await charger();

    const poussee = menuReflexion(CINQ, null, "high");
    const auto = menuReflexion(CINQ, null, null);

    expect(poussee?.filter((o) => o.coche).map((o) => o.valeur)).toEqual(["high"]);
    expect(auto?.filter((o) => o.coche).map((o) => o.valeur)).toEqual([null]);
  });
});

describe("« Auto » et le défaut du fournisseur", () => {
  // Bug attrapé : le défaut connu de l'entrée n'est pas affiché, affiché en valeur brute
  // (« Auto (medium) »), ou inventé quand l'entrée ne le connaît pas.
  it("affiche le défaut quand l'entrée le connaît, et Auto seul sinon", async () => {
    const { menuReflexion } = await charger();

    expect(menuReflexion(CINQ, "medium", null)?.[0]?.libelle).toBe("Auto (Moyenne)");
    expect(menuReflexion(CINQ, "high", null)?.[0]?.libelle).toBe("Auto (Poussée)");
    expect(menuReflexion(CINQ, null, null)?.[0]?.libelle).toBe("Auto");
  });
});

describe("bouton du sélecteur", () => {
  // Bug attrapé : le nom accessible se réduit à l'icône (lecteur d'écran muet), ou ne dit pas
  // le niveau courant.
  it("porte le libellé du niveau et le nom accessible « Réflexion : <libellé> »", async () => {
    const { boutonReflexion } = await charger();

    expect(boutonReflexion({ courant: "high", agent: null })).toEqual({
      libelle: "Poussée",
      nomAccessible: "Réflexion : Poussée",
      verrouille: false,
      raison: null,
    });
    expect(boutonReflexion({ courant: null, agent: null }).nomAccessible).toBe("Réflexion : Auto");
  });

  // Bug attrapé : le sélecteur montre le niveau de la conversation alors que l'agent impose le
  // sien (le serveur applique celui de l'agent), ou reste ouvrable sans dire pourquoi le choix
  // n'a pas d'effet.
  it("affiche le niveau fixé par l'agent et se verrouille avec la raison", async () => {
    const { boutonReflexion } = await charger();

    const bouton = boutonReflexion({ courant: "low", agent: "xhigh" });

    expect(bouton.libelle).toBe("Très poussée");
    expect(bouton.nomAccessible).toBe("Réflexion : Très poussée");
    expect(bouton.verrouille).toBe(true);
    expect(bouton.raison).toMatch(/agent/i);
  });
});

describe("niveau envoyé avec le message", () => {
  // Bug attrapé : le niveau choisi n'est pas ajouté à l'entrée de `submit` (le serveur garde son
  // défaut), ou « Auto » omet la clé : le point de reprise du fil garde le niveau d'avant.
  it("envoie le niveau choisi, et null pour Auto", async () => {
    const { champRaisonnement } = await charger();

    expect(champRaisonnement("high")).toEqual({ raisonnement: "high" });
    expect(champRaisonnement(null)).toEqual({ raisonnement: null });
    expect("raisonnement" in champRaisonnement(null)).toBe(true);
  });
});

describe("changement de modèle en cours de conversation", () => {
  const BAS = ["low", "medium", "high"];
  const SANS_XHIGH = ["low", "medium", "high", "max"];

  // Bug attrapé : le niveau courant écrase celui que l'utilisateur avait choisi pour ce modèle.
  it("reprend le niveau mémorisé pour le nouveau modèle", async () => {
    const { niveauApresChangement } = await charger();

    expect(niveauApresChangement({ courant: "high", niveaux: CINQ, memorise: "low" })).toBe("low");
  });

  // Bug attrapé : le niveau retombe sur « Auto » à chaque changement de modèle.
  it("garde le niveau courant quand le nouveau modèle le déclare", async () => {
    const { niveauApresChangement } = await charger();

    expect(niveauApresChangement({ courant: "high", niveaux: BAS, memorise: null })).toBe("high");
  });

  // Bug attrapé : un niveau absent du nouveau modèle est gardé (ignoré par le serveur), ou
  // descend alors qu'un niveau au-dessus existe.
  it("prend le plus proche au-dessus d'abord", async () => {
    const { niveauApresChangement } = await charger();

    expect(niveauApresChangement({ courant: "xhigh", niveaux: SANS_XHIGH, memorise: null })).toBe(
      "max",
    );
    expect(
      niveauApresChangement({ courant: "medium", niveaux: ["low", "high"], memorise: null }),
    ).toBe("high");
  });

  // Bug attrapé : sans niveau au-dessus, on prend le plus bas du modèle au lieu du plus proche.
  it("prend le plus proche en dessous quand rien n'existe au-dessus", async () => {
    const { niveauApresChangement } = await charger();

    expect(niveauApresChangement({ courant: "max", niveaux: BAS, memorise: null })).toBe("high");
    expect(
      niveauApresChangement({ courant: "max", niveaux: ["low", "high"], memorise: null }),
    ).toBe("high");
  });

  // Bug attrapé : « Auto » remplacé par un niveau arbitraire (le premier du modèle).
  it("laisse Auto quand la conversation est en Auto et que rien n'est mémorisé", async () => {
    const { niveauApresChangement } = await charger();

    expect(niveauApresChangement({ courant: null, niveaux: CINQ, memorise: null })).toBeNull();
  });

  // Bug attrapé : un modèle sans niveau reçoit le niveau mémorisé ou courant (ignoré et
  // signalé à chaque tour).
  it("passe en Auto pour un modèle sans niveau, même avec une mémoire", async () => {
    const { niveauApresChangement } = await charger();

    expect(niveauApresChangement({ courant: "high", niveaux: [], memorise: null })).toBeNull();
    expect(niveauApresChangement({ courant: "high", niveaux: [], memorise: "low" })).toBeNull();
  });
});
