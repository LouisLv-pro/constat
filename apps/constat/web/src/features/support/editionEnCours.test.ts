import { describe, expect, it } from "vitest";

// Spec 89, « Éditer la mise en scène » : les changements s'accumulent dans une édition en cours,
// publiée en une seule version ; un retour arrière annule le dernier changement ; un clic sur une
// barre ou une part la met en avant, un second clic l'enlève.
//
// Forme fixée par ces tests (module pur `features/support/editionEnCours.ts`) :
// - `ajouterChangement(liste, changement)` : ajoute à la fin ; un changement `texte` sur le même
//   chemin que le dernier changement de la liste le remplace (la frappe ne remplit pas l'historique) ;
// - `retourArriere(liste)` : retire le dernier changement ; liste vide inchangée ;
// - `changementMiseEnAvant(cheminGraphique, categorie, miseEnAvantActuelle)` :
//   `{type: "mise_en_avant", chemin, modalite: categorie}`, ou `modalite: null` si la catégorie
//   cliquée est déjà mise en avant ;
// - `libelleChangement(changement)` : phrase courte lisible, jamais de JSON.
// Aucune fonction ne modifie la liste reçue (état React).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Changement =
  | { type: "texte"; chemin: string; texte: string }
  | { type: "gabarit"; chemin: string; gabarit: string }
  | { type: "composition"; chemin: string; composition: string }
  | { type: "mesure"; chemin: string; mesure: string }
  | { type: "mise_en_avant"; chemin: string; modalite: string | null }
  | { type: "ordre"; chemin: string; vers: string }
  | { type: "supprimer"; chemin: string }
  | { type: "annexe"; chemin: string; valeur: boolean }
  | { type: "cle"; chemin: string; valeur: boolean }
  | { type: "ajouter"; analyse: string; vers?: string };

interface ModuleEditionEnCours {
  ajouterChangement: (liste: readonly Changement[], changement: Changement) => Changement[];
  retourArriere: (liste: readonly Changement[]) => Changement[];
  changementMiseEnAvant: (
    cheminGraphique: string,
    categorie: string,
    miseEnAvantActuelle: string | null,
  ) => Changement;
  libelleChangement: (changement: Changement) => string;
}

const CHEMIN = "./editionEnCours";

async function charger(): Promise<ModuleEditionEnCours> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleEditionEnCours;
}

const D0 = "sections[0].diapositives[0]";
const D1 = "sections[0].diapositives[1]";
const G0 = `${D0}.graphiques[0]`;

const TITRE: Changement = { type: "texte", chemin: `${D0}.titre`, texte: "La Bretagne mène" };
const GABARIT: Changement = { type: "gabarit", chemin: D0, gabarit: "chiffre_heros" };
const ORDRE: Changement = { type: "ordre", chemin: D1, vers: D0 };

describe("ajouterChangement", () => {
  // Bug attrapé : le premier changement d'une édition vide est perdu.
  it("ajoute un changement à une édition vide", async () => {
    const { ajouterChangement } = await charger();

    expect(ajouterChangement([], GABARIT)).toEqual([GABARIT]);
  });

  // Bug attrapé : un changement ajouté en tête (le retour arrière annulerait le plus ancien), ou la
  // liste de l'état React modifiée en place (pas de nouveau rendu).
  it("ajoute à la fin sans modifier la liste reçue", async () => {
    const { ajouterChangement } = await charger();
    const avant: Changement[] = [TITRE, GABARIT];

    const apres = ajouterChangement(avant, ORDRE);

    expect(apres).toEqual([TITRE, GABARIT, ORDRE]);
    expect(avant).toEqual([TITRE, GABARIT]);
  });

  // Bug attrapé : chaque frappe validée sur le même texte empile un changement ; il faut autant
  // de retours arrière que de corrections pour revenir au gabarit précédent.
  it("remplace un texte modifié deux fois de suite sur le même chemin", async () => {
    const { ajouterChangement } = await charger();
    const corrige: Changement = {
      type: "texte",
      chemin: `${D0}.titre`,
      texte: "La Bretagne domine",
    };

    const apres = ajouterChangement([GABARIT, TITRE], corrige);

    expect(apres).toEqual([GABARIT, corrige]);
  });

  // Bug attrapé : le remplacement cherche le chemin dans toute la liste et efface un texte que
  // l'utilisateur a changé avant un autre changement (l'ordre des actions est perdu).
  it("ajoute un texte sur un chemin déjà modifié quand un autre changement les sépare", async () => {
    const { ajouterChangement } = await charger();
    const corrige: Changement = {
      type: "texte",
      chemin: `${D0}.titre`,
      texte: "La Bretagne domine",
    };

    const apres = ajouterChangement([TITRE, GABARIT], corrige);

    expect(apres).toEqual([TITRE, GABARIT, corrige]);
  });

  // Bug attrapé : le remplacement compare le type sans le chemin et écrase le titre par le
  // commentaire.
  it("ajoute un texte d'un autre chemin après un texte", async () => {
    const { ajouterChangement } = await charger();
    const commentaire: Changement = {
      type: "texte",
      chemin: `${D0}.commentaire`,
      texte: "Elle pèse 12,7 %.",
    };

    expect(ajouterChangement([TITRE], commentaire)).toEqual([TITRE, commentaire]);
  });

  // Bug attrapé : le remplacement s'applique à tous les types ; deux choix de gabarit successifs
  // n'en laissent qu'un et le retour arrière saute le premier.
  it("garde deux changements de gabarit successifs sur la même diapositive", async () => {
    const { ajouterChangement } = await charger();
    const synthese: Changement = { type: "gabarit", chemin: D0, gabarit: "synthese" };

    expect(ajouterChangement([GABARIT], synthese)).toEqual([GABARIT, synthese]);
  });
});

describe("retourArriere", () => {
  // Bug attrapé (critère web de la spec) : le retour arrière retire le premier changement, ou
  // vide toute l'édition en cours.
  it("retire le dernier changement seulement", async () => {
    const { retourArriere } = await charger();
    const avant: Changement[] = [TITRE, GABARIT, ORDRE];

    const apres = retourArriere(avant);

    expect(apres).toEqual([TITRE, GABARIT]);
    expect(avant).toEqual([TITRE, GABARIT, ORDRE]);
  });

  // Cas limite : un retour arrière sans changement ne lève pas et laisse l'édition vide.
  it("laisse une édition vide inchangée", async () => {
    const { retourArriere } = await charger();

    expect(retourArriere([])).toEqual([]);
  });

  // Bug attrapé : après un remplacement de texte, le retour arrière revient au texte d'avant la
  // correction au lieu d'annuler le texte (deux entrées gardées pour un seul geste).
  it("annule un texte corrigé deux fois en un seul retour arrière", async () => {
    const { ajouterChangement, retourArriere } = await charger();
    const corrige: Changement = {
      type: "texte",
      chemin: `${D0}.titre`,
      texte: "La Bretagne domine",
    };

    const liste = ajouterChangement(ajouterChangement([GABARIT], TITRE), corrige);

    expect(retourArriere(liste)).toEqual([GABARIT]);
  });
});

describe("changementMiseEnAvant", () => {
  // Bug attrapé : le chemin de la diapositive envoyé à la place de celui du graphique, ou la
  // catégorie perdue.
  it("met en avant la catégorie cliquée d'un graphique sans mise en avant", async () => {
    const { changementMiseEnAvant } = await charger();

    expect(changementMiseEnAvant(G0, "Bretagne", null)).toEqual({
      type: "mise_en_avant",
      chemin: G0,
      modalite: "Bretagne",
    });
  });

  // Bug attrapé : un clic sur une autre barre enlève la mise en avant au lieu de la déplacer.
  it("déplace la mise en avant vers une autre catégorie", async () => {
    const { changementMiseEnAvant } = await charger();

    expect(changementMiseEnAvant(G0, "Normandie", "Bretagne")).toEqual({
      type: "mise_en_avant",
      chemin: G0,
      modalite: "Normandie",
    });
  });

  // Bug attrapé : le second clic sur la même barre la remet en avant ; on ne peut plus l'enlever.
  it("enlève la mise en avant au second clic sur la même catégorie", async () => {
    const { changementMiseEnAvant } = await charger();

    expect(changementMiseEnAvant(G0, "Bretagne", "Bretagne")).toEqual({
      type: "mise_en_avant",
      chemin: G0,
      modalite: null,
    });
  });
});

describe("libelleChangement", () => {
  const TOUS: Changement[] = [
    TITRE,
    GABARIT,
    { type: "composition", chemin: G0, composition: "anneau" },
    { type: "mesure", chemin: G0, mesure: "part" },
    { type: "mise_en_avant", chemin: G0, modalite: "Bretagne" },
    ORDRE,
    { type: "supprimer", chemin: D1 },
    { type: "annexe", chemin: D1, valeur: true },
    { type: "cle", chemin: D1, valeur: true },
    { type: "ajouter", analyse: "ventes-par-region" },
  ];

  // Bug attrapé : l'historique de l'édition affiche le changement en JSON brut
  // (`{"type":"gabarit",...}`) ou une chaîne vide pour un type oublié.
  it.each(TOUS.map((c) => [c.type, c] as const))(
    "décrit un changement %s par une phrase, sans JSON",
    async (_type, changement) => {
      const { libelleChangement } = await charger();

      const libelle = libelleChangement(changement);

      expect(libelle.trim()).not.toBe("");
      expect(libelle).not.toMatch(/[{}]/);
      expect(libelle).not.toMatch(/"type"|"chemin"/);
    },
  );

  // Bug attrapé : un libellé générique (« Changement ») pour tous les types : l'utilisateur ne
  // sait pas ce que le retour arrière va annuler.
  it("donne un libellé différent à chaque type de changement", async () => {
    const { libelleChangement } = await charger();

    expect(new Set(TOUS.map((c) => libelleChangement(c))).size).toBe(TOUS.length);
  });
});

// Ajout de l'implémentation (spec 89) : avancer et reculer une diapositive au clavier, alternative
// au glisser-déposer ; simple arithmétique de chemins, aucune règle de composition.
interface ModuleDeplacement {
  versPourDeplacer: (chemins: readonly string[], chemin: string, sens: -1 | 1) => string | null;
  cheminApresDeplacement: (
    chemins: readonly string[],
    chemin: string | null,
    vers: string,
  ) => string | null;
}

async function chargerDeplacement(): Promise<ModuleDeplacement> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleDeplacement;
}

const S0 = [
  "sections[0].diapositives[0]",
  "sections[0].diapositives[1]",
  "sections[0].diapositives[2]",
];
const S1 = ["sections[1].diapositives[0]", "sections[1].diapositives[1]"];
const CONTENU = [...S0, ...S1];

describe("versPourDeplacer", () => {
  // Bug attrapé : avancer place la diapositive après la précédente (rien ne bouge).
  it("avance une diapositive avant la précédente", async () => {
    const { versPourDeplacer } = await chargerDeplacement();

    expect(versPourDeplacer(CONTENU, S0[2] as string, -1)).toBe(S0[1]);
  });

  // Bug attrapé : reculer vise la suivante (« avant la suivante » : rien ne bouge).
  it("recule une diapositive avant celle d'après la suivante", async () => {
    const { versPourDeplacer } = await chargerDeplacement();

    expect(versPourDeplacer(CONTENU, S0[0] as string, 1)).toBe(S0[2]);
  });

  // Bug attrapé : reculer derrière la dernière d'une section vise la première de la section
  // suivante, ce qui change de section sans dépasser la dernière.
  it("recule en fin de section quand la suivante est la dernière de sa section", async () => {
    const { versPourDeplacer } = await chargerDeplacement();

    expect(versPourDeplacer(CONTENU, S0[1] as string, 1)).toBe("sections[0]");
    expect(versPourDeplacer(CONTENU, S1[0] as string, 1)).toBe("sections[1]");
  });

  // Cas limites : la première n'avance pas, la dernière ne recule pas, un chemin inconnu rien.
  it("ne déplace pas au-delà des bords", async () => {
    const { versPourDeplacer } = await chargerDeplacement();

    expect(versPourDeplacer(CONTENU, S0[0] as string, -1)).toBeNull();
    expect(versPourDeplacer(CONTENU, S1[1] as string, 1)).toBeNull();
    expect(versPourDeplacer(CONTENU, "couverture", 1)).toBeNull();
  });

  // Bug attrapé : les diapositives répétées (même chemin) comptent comme plusieurs crans.
  it("compte une fois une diapositive répétée", async () => {
    const { versPourDeplacer } = await chargerDeplacement();
    const repetees = [S0[0] as string, S0[1] as string, S0[1] as string, S0[2] as string];

    expect(versPourDeplacer(repetees, S0[2] as string, -1)).toBe(S0[1]);
  });
});

describe("cheminApresDeplacement", () => {
  // Bug attrapé : après un déplacement, l'affichage reste sur l'ancien chemin et un second
  // « avancer » déplace une autre diapositive.
  it("suit la diapositive déplacée dans sa section et vers une autre", async () => {
    const { cheminApresDeplacement } = await chargerDeplacement();

    expect(cheminApresDeplacement(CONTENU, S0[2] as string, S0[1] as string)).toBe(S0[1]);
    expect(cheminApresDeplacement(CONTENU, S0[0] as string, S0[2] as string)).toBe(S0[1]);
    expect(cheminApresDeplacement(CONTENU, S0[1] as string, "sections[0]")).toBe(S0[2]);
    expect(cheminApresDeplacement(CONTENU, S0[2] as string, "sections[1]")).toBe(
      "sections[1].diapositives[2]",
    );
    expect(cheminApresDeplacement(CONTENU, S1[0] as string, S0[1] as string)).toBe(S0[1]);
  });

  // Une diapositive ajoutée après celle affichée : avant la suivante, ou en fin de section.
  it("place une diapositive ajoutée juste après la diapositive affichée", async () => {
    const { versApres } = (await import(/* @vite-ignore */ CHEMIN)) as {
      versApres: (chemins: readonly string[], chemin: string | null) => string | null;
    };

    expect(versApres(CONTENU, S0[0] as string)).toBe(S0[1]);
    expect(versApres(CONTENU, S0[2] as string)).toBe("sections[0]");
    expect(versApres(CONTENU, "sections[1]")).toBe(S1[0]);
    expect(versApres(CONTENU, "conclusion")).toBe("sections[1]");
  });

  // Une diapositive ajoutée prend la place de sa destination.
  it("donne la place d'une diapositive ajoutée", async () => {
    const { cheminApresDeplacement } = await chargerDeplacement();

    expect(cheminApresDeplacement(CONTENU, null, S0[1] as string)).toBe(S0[1]);
    expect(cheminApresDeplacement(CONTENU, null, "sections[1]")).toBe(
      "sections[1].diapositives[2]",
    );
  });
});
