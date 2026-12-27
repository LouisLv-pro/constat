import { describe, expect, it } from "vitest";

// Spec 32 (interface) : Paramètres, groupe « Projet », rubrique « Journal » : les compteurs, les
// derniers événements, « En faire un cas témoin » sur les lignes qui le permettent, et la phrase
// « Ce journal reste sur ce poste. ».
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/parametres/journal.ts`.
// L'entrée est ce que rend l'action `lire_journal` (`trente_jours`, `depuis_le_debut`, `derniers`) :
// - `PHRASE_CONFIDENTIALITE` : « Ce journal reste sur ce poste. » ;
// - `resumeJournal(lecture)` : `{ phrase, trenteJours: Ligne[], depuisLeDebut: Ligne[], derniers }`
//   avec `Ligne = { libelle, valeur }` (deux textes) ; une ligne par compteur : requêtes, refus de
//   requêtes (part en pourcentage), supports publiés, refus au premier essai (une ligne par
//   motif), textes réécrits par support, supports à requête certifiée, avis hauts, avis bas ;
//   `derniers` garde l'ordre reçu, chaque événement portant `cas` (peut-on en faire un cas témoin) ;
// - `peutEnFaireUnCas(evenement)` : vrai pour `refus_support`, `texte_reecrit` et un avis `bas`,
//   faux pour tout le reste (y compris un avis `haut`).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Evenement {
  quand: string;
  type: string;
  fil: string | null;
  details: Record<string, unknown>;
}

interface Compteurs {
  requetes: number;
  refus_requetes: number;
  part_refus_requetes: number;
  supports: number;
  part_refus_premier_essai: Record<string, number>;
  textes_reecrits: number;
  textes_reecrits_par_support: number;
  part_supports_certifies: number;
  avis_hauts: number;
  avis_bas: number;
}

interface Lecture {
  trente_jours: Compteurs;
  depuis_le_debut: Compteurs;
  derniers: Evenement[];
}

interface Ligne {
  libelle: string;
  valeur: string;
}

interface Resume {
  phrase: string;
  trenteJours: Ligne[];
  depuisLeDebut: Ligne[];
  derniers: (Evenement & { cas: boolean })[];
}

interface ModuleJournal {
  PHRASE_CONFIDENTIALITE: string;
  resumeJournal: (lecture: Lecture) => Resume;
  peutEnFaireUnCas: (evenement: Evenement) => boolean;
}

const CHEMIN = "./journal";

async function charger(): Promise<ModuleJournal> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleJournal>;
  return module as ModuleJournal;
}

const RECENTS: Compteurs = {
  requetes: 5,
  refus_requetes: 1,
  part_refus_requetes: 0.2,
  supports: 5,
  part_refus_premier_essai: { chiffres: 0.2, forme: 0.2 },
  textes_reecrits: 3,
  textes_reecrits_par_support: 0.6,
  part_supports_certifies: 0.4,
  avis_hauts: 2,
  avis_bas: 1,
};

const TOTAUX: Compteurs = {
  requetes: 31,
  refus_requetes: 4,
  part_refus_requetes: 4 / 31,
  supports: 12,
  part_refus_premier_essai: { chiffres: 0.25 },
  textes_reecrits: 17,
  textes_reecrits_par_support: 17 / 12,
  part_supports_certifies: 0.5,
  avis_hauts: 6,
  avis_bas: 2,
};

function evenement(type: string, details: Record<string, unknown> = {}): Evenement {
  return { quand: "2026-12-01T09:00:00Z", type, fil: null, details };
}

const LECTURE: Lecture = {
  trente_jours: RECENTS,
  depuis_le_debut: TOTAUX,
  derniers: [
    evenement("requete", { analyse: "a1", avertissements: [] }),
    evenement("refus_support", { motif: "chiffres", regles: [] }),
    evenement("avis", { avis: "haut", motif: "", message: "m1", cible: "reponse" }),
  ],
};

function ligne(lignes: Ligne[], motif: RegExp): Ligne {
  const trouvees = lignes.filter((l) => motif.test(l.libelle));
  expect(trouvees, `libellé ${motif}`).toHaveLength(1);
  return trouvees[0] as Ligne;
}

describe("resumeJournal", () => {
  it("porte la phrase de confidentialité exacte de la spec", async () => {
    // Bug attrapé : phrase reformulée ou absente, alors que la spec la fixe.
    const { PHRASE_CONFIDENTIALITE, resumeJournal } = await charger();

    expect(PHRASE_CONFIDENTIALITE).toBe("Ce journal reste sur ce poste.");
    expect(resumeJournal(LECTURE).phrase).toBe("Ce journal reste sur ce poste.");
  });

  it("affiche les compteurs des trente derniers jours", async () => {
    // Bug attrapé : une fenêtre affichée avec les valeurs de l'autre.
    const { resumeJournal } = await charger();

    const { trenteJours } = resumeJournal(LECTURE);

    expect(ligne(trenteJours, /^requêtes/i).valeur).toBe("5");
    expect(ligne(trenteJours, /refus.*requêtes/i).valeur).toMatch(/^20\s?%$/);
    expect(ligne(trenteJours, /supports.*publiés/i).valeur).toBe("5");
    expect(ligne(trenteJours, /réécrit/i).valeur).toMatch(/^0[,.]6$/);
    expect(ligne(trenteJours, /certifi/i).valeur).toMatch(/^40\s?%$/);
    expect(ligne(trenteJours, /avis hauts/i).valeur).toBe("2");
    expect(ligne(trenteJours, /avis bas/i).valeur).toBe("1");
  });

  it("affiche les compteurs depuis le début", async () => {
    // Bug attrapé : seule la fenêtre de 30 jours est affichée.
    const { resumeJournal } = await charger();

    const { depuisLeDebut } = resumeJournal(LECTURE);

    expect(ligne(depuisLeDebut, /^requêtes/i).valeur).toBe("31");
    expect(ligne(depuisLeDebut, /supports.*publiés/i).valeur).toBe("12");
    expect(ligne(depuisLeDebut, /avis hauts/i).valeur).toBe("6");
    expect(ligne(depuisLeDebut, /avis bas/i).valeur).toBe("2");
  });

  it("affiche une ligne par motif de refus au premier essai", async () => {
    // Bug attrapé : les motifs sont fondus en un seul pourcentage (on ne voit plus lequel domine).
    const { resumeJournal } = await charger();

    const { trenteJours } = resumeJournal(LECTURE);
    const lignes = trenteJours.filter((l) => /premier essai/i.test(l.libelle));

    expect(lignes).toHaveLength(2);
    expect(lignes.map((l) => l.libelle).join(" ")).toMatch(/chiffres/);
    expect(lignes.map((l) => l.libelle).join(" ")).toMatch(/forme/);
    expect(lignes.every((l) => /^20\s?%$/.test(l.valeur))).toBe(true);
  });

  it("n'affiche aucune ligne de motif quand aucun refus au premier essai", async () => {
    // Bug attrapé : des lignes à 0 % pour tous les motifs possibles, qui noient la rubrique.
    const { resumeJournal } = await charger();
    const lecture: Lecture = {
      ...LECTURE,
      trente_jours: { ...RECENTS, part_refus_premier_essai: {} },
    };

    const { trenteJours } = resumeJournal(lecture);

    expect(trenteJours.filter((l) => /premier essai/i.test(l.libelle))).toHaveLength(0);
  });

  it("garde l'ordre des derniers événements et marque ceux dont on peut faire un cas", async () => {
    // Bug attrapé : liste retriée, ou bouton « cas témoin » sur toutes les lignes.
    const { resumeJournal } = await charger();

    const { derniers } = resumeJournal(LECTURE);

    expect(derniers.map((e) => e.type)).toEqual(["requete", "refus_support", "avis"]);
    expect(derniers.map((e) => e.cas)).toEqual([false, true, false]);
  });

  it("rend des compteurs à zéro et aucune ligne d'événement pour un journal vide", async () => {
    // Bug attrapé : « NaN % » affiché sur un projet neuf.
    const { resumeJournal } = await charger();
    const zero: Compteurs = {
      requetes: 0,
      refus_requetes: 0,
      part_refus_requetes: 0,
      supports: 0,
      part_refus_premier_essai: {},
      textes_reecrits: 0,
      textes_reecrits_par_support: 0,
      part_supports_certifies: 0,
      avis_hauts: 0,
      avis_bas: 0,
    };

    const resume = resumeJournal({ trente_jours: zero, depuis_le_debut: zero, derniers: [] });

    expect(resume.derniers).toEqual([]);
    expect(ligne(resume.trenteJours, /^requêtes/i).valeur).toBe("0");
    expect(JSON.stringify(resume)).not.toMatch(/NaN|undefined|Infinity/);
  });
});

describe("peutEnFaireUnCas", () => {
  it.each([
    ["refus_support", {}, true],
    ["texte_reecrit", {}, true],
    ["avis", { avis: "bas" }, true],
    ["avis", { avis: "haut" }, false],
    ["requete", {}, false],
    ["refus_requete", {}, false],
    ["support", {}, false],
    ["rejeu", {}, false],
    ["note", {}, false],
  ])("%s %j : %s", async (type, details, attendu) => {
    // Bug attrapé : le bouton « En faire un cas témoin » sur un événement que l'agent refuserait
    // d'exporter (erreur au clic).
    const { peutEnFaireUnCas } = await charger();

    expect(peutEnFaireUnCas(evenement(type, details as Record<string, unknown>))).toBe(attendu);
  });
});
