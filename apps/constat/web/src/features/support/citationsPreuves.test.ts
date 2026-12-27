import { describe, expect, it } from "vitest";

// Spec 51 : chiffre tiré d'un document dans l'onglet « Preuves » et le badge de confiance.
// Logique pure de `features/support/preuves.ts` (compatible avec les specs 29 et 31).
//
// Forme imposée à `features/support/preuves.ts` :
// - `libelleConfiance(fiche)` reconnaît `confiance: "verifie_avec_citations"` :
//   - « Chiffres vérifiés ; 2 repris de documents » (pluriel, texte de la spec) ;
//   - « Chiffres vérifiés ; 1 repris d'un document » (singulier) ;
//   - compte depuis `fiche.citations`, sinon depuis les nombres `etat === "cite"` de `fiche.preuves` ;
//   - sans compte disponible (fiche légère d'un artefact), rend un libellé commençant par
//     « Chiffres vérifiés » qui mentionne les documents/citations (jamais « Chiffres non vérifiés ») ;
// - `attacherCitations(groupes, citations, documents?)` enrichit les lignes `etat === "cite"` des
//   groupes rendus par `groupesDePreuves` sans modifier les autres lignes ni toucher à la signature
//   de `groupesDePreuves` (qui porte `sens?` pour la spec 31) :
//   - `detail` : « d'après <titre>, passage <n> » (ou l'id si le titre manque), complété de
//     « (document périmé) » quand le document porte `perime: true` ;
//   - `lienPassage` : `{ rubrique: "connaissances", document: <id>, passage: <n> }`.
// Chargé par import dynamique sur un chemin variable pour que `tsc` reste vert en phase rouge.

type Etat = "retrouve" | "exempte" | "absent" | "cite";
type Confiance = "verifie" | "verifie_avec_citations" | "a_verifier" | "non_verifie";

interface CitationPreuve {
  chemin: string;
  nombre: string;
  document: string;
  passage: number;
}

interface DocumentProvenance {
  id: string;
  titre: string;
  depose_le: string | null;
  perime: boolean;
}

interface PreuveTexte {
  chemin: string;
  nombres: {
    nombre: string;
    etat: Etat;
    cellules?: {
      analyse: string;
      colonne: string;
      ligne: number;
      repere: Record<string, string>;
    }[];
    raison?: string;
  }[];
}

interface LienPassage {
  rubrique: "connaissances";
  document: string;
  passage: number;
}

interface LignePreuve {
  nombre: string;
  etat: Etat;
  detail: string;
  lienPassage?: LienPassage;
}

interface ConstatSens {
  chemin: string;
  nature: "direction" | "superlatif" | "pic" | "cause";
  constat: string;
}

interface GroupePreuves {
  cle: string;
  textes: { chemin: string; champ: string; nombres: LignePreuve[]; sens?: ConstatSens[] }[];
}

interface FicheConfianceCitations {
  confiance?: Confiance;
  preuves?: PreuveTexte[];
  citations?: CitationPreuve[];
  provenance?: {
    analyses: { id: string; avertissements: { code: string; texte: string }[] }[];
    documents?: DocumentProvenance[];
  };
}

interface ModulePreuvesCitations {
  libelleConfiance: (fiche: FicheConfianceCitations) => string;
  groupesDePreuves: (preuves: PreuveTexte[], sens?: ConstatSens[]) => GroupePreuves[];
  attacherCitations: (
    groupes: GroupePreuves[],
    citations: CitationPreuve[],
    documents?: DocumentProvenance[],
  ) => GroupePreuves[];
}

const CHEMIN = "./preuves";

function en<T>(liste: T[], indice: number): T {
  const element = liste[indice];
  if (element === undefined) throw new Error(`élément ${indice} absent`);
  return element;
}

async function charger(): Promise<ModulePreuvesCitations> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModulePreuvesCitations>;
  return module as ModulePreuvesCitations;
}

const DOC_PLAN: DocumentProvenance = {
  id: "plan-2026",
  titre: "Plan 2026",
  depose_le: "2026-11-02T09:00:00+00:00",
  perime: false,
};

const DOC_PERIME: DocumentProvenance = {
  id: "ancien-plan",
  titre: "Plan 2024",
  depose_le: "2024-01-15T09:00:00+00:00",
  perime: true,
};

const CITATION_PLAN: CitationPreuve = {
  chemin: "sections[0].diapositives[0].commentaire",
  nombre: "4,2 M",
  document: "plan-2026",
  passage: 12,
};

const CITATION_PERIME: CitationPreuve = {
  chemin: "conclusion[0]",
  nombre: "3,1 M",
  document: "ancien-plan",
  passage: 4,
};

const PREUVES_MIXTE: PreuveTexte[] = [
  {
    chemin: "sections[0].diapositives[0].commentaire",
    nombres: [
      {
        nombre: "420",
        etat: "retrouve",
        cellules: [
          { analyse: "ca-par-ville", colonne: "ca", ligne: 1, repere: { ville: "Paris" } },
        ],
      },
      { nombre: "4,2 M", etat: "cite", cellules: [] },
    ],
  },
  {
    chemin: "conclusion[0]",
    nombres: [{ nombre: "3,1 M", etat: "cite", cellules: [] }],
  },
];

describe("libelleConfiance avec verifie_avec_citations (spec 51)", () => {
  it("affiche le texte de la spec avec le nombre de citations au pluriel", async () => {
    // Bug attrapé : `verifie_avec_citations` tombe dans la branche par défaut (`non_verifie`)
    // et affiche « Chiffres non vérifiés » au lieu de « Chiffres vérifiés ; 2 repris de documents ».
    const { libelleConfiance } = await charger();

    const libelle = libelleConfiance({
      confiance: "verifie_avec_citations",
      citations: [CITATION_PLAN, CITATION_PERIME],
      provenance: { analyses: [{ id: "ca-par-ville", avertissements: [] }] },
    });

    expect(libelle).toBe("Chiffres vérifiés ; 2 repris de documents");
  });

  it("met le libellé au singulier quand un seul chiffre est repris d'un document", async () => {
    // Bug attrapé : « 1 repris de documents » au pluriel pour une seule citation.
    const { libelleConfiance } = await charger();

    const libelle = libelleConfiance({
      confiance: "verifie_avec_citations",
      citations: [CITATION_PLAN],
      provenance: { analyses: [{ id: "ca-par-ville", avertissements: [] }] },
    });

    expect(libelle).toBe("Chiffres vérifiés ; 1 repris d'un document");
  });

  it("compte les nombres d'état `cite` dans `preuves` si `citations` est absent", async () => {
    // Bug attrapé : si seule la liste `preuves` est présente, le compte des citations tombe à 0.
    const { libelleConfiance } = await charger();

    const libelle = libelleConfiance({
      confiance: "verifie_avec_citations",
      preuves: PREUVES_MIXTE,
      provenance: { analyses: [{ id: "ca-par-ville", avertissements: [] }] },
    });

    expect(libelle).toBe("Chiffres vérifiés ; 2 repris de documents");
  });

  it("distingue `verifie_avec_citations` de `verifie` et de `non_verifie` même sur une fiche légère", async () => {
    // Bug attrapé : avant le chargement de `lire_preuves`, une fiche légère d'artefact n'a que
    // `confiance: "verifie_avec_citations"` et ne doit pas afficher « Chiffres non vérifiés ».
    const { libelleConfiance } = await charger();

    const libelle = libelleConfiance({ confiance: "verifie_avec_citations" });

    expect(libelle.startsWith("Chiffres vérifiés")).toBe(true);
    expect(libelle).not.toBe("Chiffres vérifiés");
    expect(libelle.toLowerCase()).toMatch(/document|citation/);
  });
});

describe("attacherCitations dans l'onglet Preuves (spec 51)", () => {
  it("affiche « d'après <titre> » et fournit le lien vers le passage pour chaque nombre `cite`", async () => {
    // Bug attrapé : un nombre `cite` n'affiche ni le titre du document ni son numéro de passage,
    // ou ne fournit pas de lien vers la rubrique `connaissances` au bon passage.
    const { groupesDePreuves, attacherCitations } = await charger();

    const groupes = attacherCitations(
      groupesDePreuves(PREUVES_MIXTE),
      [CITATION_PLAN, CITATION_PERIME],
      [DOC_PLAN, DOC_PERIME],
    );

    const commentaire = en(en(groupes, 0).textes, 0);
    const retrouve = en(commentaire.nombres, 0);
    const cite = en(commentaire.nombres, 1);

    // Le nombre calculé reste intact, sans lien de document.
    expect(retrouve.etat).toBe("retrouve");
    expect(retrouve.detail).toContain("ca-par-ville");
    expect(retrouve.lienPassage).toBeUndefined();

    // Le nombre cité dit « d'après Plan 2026 » et mène au passage 12.
    expect(cite.etat).toBe("cite");
    expect(cite.detail).toContain("d'après Plan 2026");
    expect(cite.detail).toContain("passage 12");
    expect(cite.detail.toLowerCase()).not.toContain("périmé");
    expect(cite.lienPassage).toEqual({
      rubrique: "connaissances",
      document: "plan-2026",
      passage: 12,
    });
  });

  it("signale « document périmé » dans le détail d'une citation issue d'un document périmé", async () => {
    // Bug attrapé : la mention « document périmé » est oubliée dans l'onglet Preuves alors que
    // `provenance.documents` porte `perime: true`.
    const { groupesDePreuves, attacherCitations } = await charger();

    const groupes = attacherCitations(
      groupesDePreuves(PREUVES_MIXTE),
      [CITATION_PLAN, CITATION_PERIME],
      [DOC_PLAN, DOC_PERIME],
    );

    const conclusion = en(en(groupes, 1).textes, 0);
    const citePerime = en(conclusion.nombres, 0);

    expect(citePerime.detail).toContain("d'après Plan 2024");
    expect(citePerime.detail).toContain("passage 4");
    expect(citePerime.detail.toLowerCase()).toContain("document périmé");
    expect(citePerime.lienPassage).toEqual({
      rubrique: "connaissances",
      document: "ancien-plan",
      passage: 4,
    });
  });

  it("se replie sur l'identifiant du document si `provenance.documents` est absent", async () => {
    // Bug attrapé : crash ou « d'après undefined » quand la liste des documents de provenance
    // ne contient pas l'entrée correspondante.
    const { groupesDePreuves, attacherCitations } = await charger();

    const groupes = attacherCitations(groupesDePreuves(PREUVES_MIXTE), [CITATION_PLAN]);

    const cite = en(en(en(groupes, 0).textes, 0).nombres, 1);
    expect(cite.detail).toContain("d'après plan-2026");
    expect(cite.detail).toContain("passage 12");
    expect(cite.lienPassage).toEqual({
      rubrique: "connaissances",
      document: "plan-2026",
      passage: 12,
    });
  });

  it("distingue deux citations dans le même texte et conserve les constats de sens", async () => {
    // Bug attrapé : indexation des citations par seul `chemin` (la seconde citation du même texte
    // écrase la première) ou perte de `sens` (spec 31) lors de la copie des groupes.
    const { groupesDePreuves, attacherCitations } = await charger();
    const chemin = "sections[0].diapositives[0].commentaire";
    const preuvesDeux: PreuveTexte[] = [
      {
        chemin,
        nombres: [
          { nombre: "4,2 M", etat: "cite", cellules: [] },
          { nombre: "3,1 M", etat: "cite", cellules: [] },
        ],
      },
    ];
    const sens: ConstatSens[] = [
      { chemin, nature: "cause", constat: 'cause affirmée sans événement : "grâce à"' },
    ];
    const secondeCitation: CitationPreuve = {
      chemin,
      nombre: "3,1 M",
      document: "ancien-plan",
      passage: 4,
    };

    const groupes = attacherCitations(
      groupesDePreuves(preuvesDeux, sens),
      [CITATION_PLAN, secondeCitation],
      [DOC_PLAN, DOC_PERIME],
    );

    const texte = en(en(groupes, 0).textes, 0);
    const premiere = en(texte.nombres, 0);
    const seconde = en(texte.nombres, 1);
    expect(premiere.lienPassage).toEqual({
      rubrique: "connaissances",
      document: "plan-2026",
      passage: 12,
    });
    expect(seconde.lienPassage).toEqual({
      rubrique: "connaissances",
      document: "ancien-plan",
      passage: 4,
    });
    expect(seconde.detail.toLowerCase()).toContain("document périmé");
    expect(texte.sens).toEqual(sens);
  });
});
