import { describe, expect, it } from "vitest";

// Spec 52 : relecture d'un support, à la demande. Logique pure de l'onglet « Preuves » pour
// grouper les remarques du relecteur par diapositive, les distinguer des constats du code,
// afficher « Rien à signaler » pour une liste vide, compter les rejets et ouvrir l'édition
// sur le bon chemin.
//
// Forme fixée par ces tests (la spec ne nomme pas le module), dans
// `features/support/relecture.ts` :
// - `BADGE_RELECTURE` : libellé fixe `"Remarque du relecteur"` (distinct de `"Vérifié"`) ;
// - `groupesDeRemarques(remarques)` : range les remarques par diapositive
//   (`sections[i].diapositives[j]`), les autres chemins sous `"support"`, dans l'ordre
//   d'apparition ; chaque groupe porte `{ cle, libelle, remarques }` ;
// - `messageRelectureVide(remarques)` : `"Rien à signaler"` si la liste est vide, `null` sinon ;
// - `libelleRejets(rejets)` : `"1 remarque écartée par le contrôle"` /
//   `"N remarques écartées par le contrôle"`, ou `null` si vide ;
// - `cibleEditionRemarque(remarque)` : `{ chemin, diapositive }` pour « Modifier le texte »
//   et « Aller à la diapositive » (`diapositive` est `"sections[i].diapositives[j]"` ou `null`) ;
// - `peutRelire(aRejeu)` : `false` sans `rejeu.json`, `true` sinon ;
// - `cleVersionRelecture(support, version)` : clé en mémoire de l'interface par version.
//
// Chargé par import dynamique pour que `tsc` reste vert en phase rouge.

type NatureRemarque =
  | "texte_contredit_donnees"
  | "conclusion_non_etayee"
  | "redite"
  | "titre_sans_message"
  | "cause_non_etayee"
  | "ordre"
  | "manque";

interface RemarqueRelecture {
  chemin: string;
  nature: NatureRemarque;
  texte: string;
}

interface GroupeRemarques {
  cle: string;
  libelle: string;
  remarques: RemarqueRelecture[];
}

interface CibleEdition {
  chemin: string;
  diapositive: string | null;
}

interface ModuleRelecture {
  BADGE_RELECTURE: string;
  groupesDeRemarques: (remarques: RemarqueRelecture[]) => GroupeRemarques[];
  messageRelectureVide: (remarques: RemarqueRelecture[]) => string | null;
  libelleRejets: (rejets: string[]) => string | null;
  cibleEditionRemarque: (remarque: RemarqueRelecture) => CibleEdition;
  peutRelire: (aRejeu: boolean) => boolean;
  cleVersionRelecture: (support: string, version: number) => string;
}

const CHEMIN = "./relecture";

async function charger(): Promise<ModuleRelecture> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleRelecture>;
  return module as ModuleRelecture;
}

function en<T>(liste: T[], indice: number): T {
  const element = liste[indice];
  if (element === undefined) throw new Error(`élément ${indice} absent`);
  return element;
}

const REMARQUE_DIAPO_0_TITRE: RemarqueRelecture = {
  chemin: "sections[0].diapositives[0].titre",
  nature: "texte_contredit_donnees",
  texte: "Le titre dit forte hausse alors que l'analyse montre +2 %.",
};

const REMARQUE_DIAPO_0_COMM: RemarqueRelecture = {
  chemin: "sections[0].diapositives[0].commentaire",
  nature: "cause_non_etayee",
  texte: "La cause avancée ne s'appuie sur aucun événement du journal.",
};

const REMARQUE_DIAPO_1: RemarqueRelecture = {
  chemin: "sections[0].diapositives[1].titre",
  nature: "redite",
  texte: "Cette diapositive reprend le même constat que la première.",
};

const REMARQUE_CONCLUSION: RemarqueRelecture = {
  chemin: "conclusion[0]",
  nature: "conclusion_non_etayee",
  texte: "La conclusion ne découle d'aucune diapositive.",
};

describe("groupesDeRemarques", () => {
  it("regroupe les remarques par diapositive et range le support entier sous « support »", async () => {
    // Bug attrapé : les remarques sont affichées en vrac, ou deux remarques sur la même
    // diapositive (titre et commentaire) créent deux groupes séparés.
    const { groupesDeRemarques } = await charger();

    const groupes = groupesDeRemarques([
      REMARQUE_DIAPO_0_TITRE,
      REMARQUE_DIAPO_1,
      REMARQUE_DIAPO_0_COMM,
      REMARQUE_CONCLUSION,
    ]);

    expect(groupes).toHaveLength(3);
    expect(en(groupes, 0).cle).toBe("sections[0].diapositives[0]");
    expect(en(groupes, 0).remarques).toEqual([REMARQUE_DIAPO_0_TITRE, REMARQUE_DIAPO_0_COMM]);
    expect(en(groupes, 1).cle).toBe("sections[0].diapositives[1]");
    expect(en(groupes, 1).remarques).toEqual([REMARQUE_DIAPO_1]);
    expect(en(groupes, 2).cle).toBe("support");
    expect(en(groupes, 2).remarques).toEqual([REMARQUE_CONCLUSION]);
  });

  it("rend une liste vide quand aucune remarque n'est reçue", async () => {
    // Bug attrapé : un groupe vide fantôme apparaît quand la relecture n'a rien trouvé.
    const { groupesDeRemarques } = await charger();

    expect(groupesDeRemarques([])).toEqual([]);
  });
});

describe("distinction visuelle et état vide", () => {
  it("porte le libellé « Remarque du relecteur » distinct de « Vérifié »", async () => {
    // Bug attrapé : une remarque du modèle est affichée avec le même badge que les constats
    // vérifiés par le code.
    const { BADGE_RELECTURE } = await charger();

    expect(BADGE_RELECTURE).toBe("Remarque du relecteur");
    expect(BADGE_RELECTURE.toLowerCase()).not.toContain("vérifié");
  });

  it("affiche « Rien à signaler » pour une liste vide et rien quand il y a des remarques", async () => {
    // Bug attrapé : une relecture sans remarque laisse un bloc vide muet, ou affiche
    // « Rien à signaler » alors qu'il y a des remarques.
    const { messageRelectureVide } = await charger();

    expect(messageRelectureVide([])).toBe("Rien à signaler");
    expect(messageRelectureVide([REMARQUE_DIAPO_0_TITRE])).toBeNull();
  });

  it("compte les remarques écartées par le contrôle au singulier et au pluriel", async () => {
    // Bug attrapé : les rejets du contrôle sont tus ou mal accordés.
    const { libelleRejets } = await charger();

    expect(libelleRejets([])).toBeNull();
    expect(libelleRejets(["Remarque écartée : chemin x absent du support."])).toBe(
      "1 remarque écartée par le contrôle",
    );
    expect(
      libelleRejets([
        "Remarque sur sections[0].titre écartée : nature « x » hors liste.",
        "Remarque écartée : chemin y absent du support.",
      ]),
    ).toBe("2 remarques écartées par le contrôle");
  });
});

describe("cibleEditionRemarque (« Modifier le texte » et « Aller à la diapositive »)", () => {
  it("ouvre l'édition sur le chemin exact d'une diapositive et résout sa clé de diapositive", async () => {
    // Bug attrapé : « Modifier le texte » tronque le chemin ou ouvre toujours le titre de la
    // première diapositive au lieu du champ exact (ex. commentaire de la diapo 1).
    const { cibleEditionRemarque } = await charger();

    expect(cibleEditionRemarque(REMARQUE_DIAPO_0_COMM)).toEqual({
      chemin: "sections[0].diapositives[0].commentaire",
      diapositive: "sections[0].diapositives[0]",
    });
    expect(cibleEditionRemarque(REMARQUE_DIAPO_1)).toEqual({
      chemin: "sections[0].diapositives[1].titre",
      diapositive: "sections[0].diapositives[1]",
    });
  });

  it("ouvre l'édition sur le chemin exact d'un texte du support entier sans diapositive cible", async () => {
    // Bug attrapé : une remarque sur la conclusion ou le titre de couverture échoue à ouvrir
    // l'édition ou produit une clé de diapositive invalide.
    const { cibleEditionRemarque } = await charger();

    expect(cibleEditionRemarque(REMARQUE_CONCLUSION)).toEqual({
      chemin: "conclusion[0]",
      diapositive: null,
    });
  });
});

describe("disponibilité et mémoire par version", () => {
  it("rend la relecture indisponible sans rejeu.json", async () => {
    // Bug attrapé : le bouton « Relire ce support » reste actif sur une ancienne version sans
    // `rejeu.json` et provoque un refus côté serveur.
    const { peutRelire } = await charger();

    expect(peutRelire(false)).toBe(false);
    expect(peutRelire(true)).toBe(true);
  });

  it("distingue deux versions d'un même support et deux supports différents en mémoire", async () => {
    // Bug attrapé : les remarques de la v1 restent affichées après passage à la v2.
    const { cleVersionRelecture } = await charger();

    const v1 = cleVersionRelecture("bilan-ventes", 1);
    const v2 = cleVersionRelecture("bilan-ventes", 2);
    const autre = cleVersionRelecture("autre-support", 1);

    expect(v1).not.toBe(v2);
    expect(v1).not.toBe(autre);
  });
});
