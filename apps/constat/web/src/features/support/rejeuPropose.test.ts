import { describe, expect, it } from "vitest";

// Spec 47, « Rejeu proposé au bon endroit » : sous une source redéposée (barre du projet) et
// dans l'en-tête d'un support issu d'une automatisation dont une source a changé.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur
// `features/support/rejeuPropose.ts` :
// - `MAX_PROPOSITIONS_SOURCE` : 3 ;
// - `propositionsPourSource(table, automatisations, qualite?, contrats?)` rend
//   `{ lignes, autres, libelleAutres }` :
//   - `lignes` : au plus 3 entrées `{ automatisationId, titre, texte, rejouable, raisonBlocage }`
//     pour les automatisations qui attendent `table` (`texte` : `"\"<titre>\" utilise cette source."`) ;
//   - `autres` : nombre d'automatisations au-delà de 3 (0 sinon) ;
//   - `libelleAutres` : `"et n autres"` (`"et 1 autre"` au singulier) si `autres > 0`, sinon `null` ;
//   - si un test bloquant de qualité (spec 27) est en échec sur une source attendue par
//     l'automatisation : `rejouable` vaut `false` et `raisonBlocage` porte le constat du test ;
// - `bandeauRejeuSupport(fiche, automatisations, qualite?, contrats?)` : `null` si le support
//   n'est pas issu d'une automatisation dont `sources_plus_recentes` vaut `true`, sinon
//   `{ automatisationId, texte: "Données plus récentes disponibles.", rejouable, raisonBlocage }`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface AutomatisationRejeu {
  id: string;
  titre: string;
  support: string;
  sources?: unknown;
  derniere_execution: string | null;
  sources_plus_recentes?: boolean;
}

interface ControleQualite {
  controle_le: string;
  empreinte: string;
  resultats: { id: number; etat: "ok" | "echec" | "erreur"; constate: string }[];
}

interface ContratOuvert {
  contrat: {
    table: string;
    tests?: { id?: number; type: string; severite: "bloquant" | "avertissement" }[];
  };
}

interface LigneRejeuSource {
  automatisationId: string;
  titre: string;
  texte: string;
  rejouable: boolean;
  raisonBlocage: string | null;
}

interface PropositionsSource {
  lignes: LigneRejeuSource[];
  autres: number;
  libelleAutres: string | null;
}

interface BandeauRejeuSupport {
  automatisationId: string;
  texte: string;
  rejouable: boolean;
  raisonBlocage: string | null;
}

interface ModuleRejeuPropose {
  MAX_PROPOSITIONS_SOURCE: number;
  propositionsPourSource: (
    table: string,
    automatisations: readonly AutomatisationRejeu[],
    qualite?: Record<string, ControleQualite>,
    contrats?: Record<string, ContratOuvert>,
  ) => PropositionsSource;
  bandeauRejeuSupport: (
    fiche: { support: string; automatisation?: string },
    automatisations: readonly AutomatisationRejeu[],
    qualite?: Record<string, ControleQualite>,
    contrats?: Record<string, ContratOuvert>,
  ) => BandeauRejeuSupport | null;
}

const CHEMIN = "./rejeuPropose";

async function charger(): Promise<ModuleRejeuPropose> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleRejeuPropose;
}

function auto(
  id: string,
  titre: string,
  sources: unknown,
  surcharge: Partial<AutomatisationRejeu> = {},
): AutomatisationRejeu {
  return {
    id,
    titre,
    support: id,
    sources,
    derniere_execution: null,
    sources_plus_recentes: false,
    ...surcharge,
  };
}

const CONTRAT_BLOQUANT: Record<string, ContratOuvert> = {
  ventes: {
    contrat: {
      table: "ventes",
      tests: [
        { id: 1, type: "non_nul", severite: "bloquant" },
        { id: 2, type: "plage", severite: "avertissement" },
      ],
    },
  },
  magasins: {
    contrat: {
      table: "magasins",
      tests: [{ id: 1, type: "lignes_min", severite: "bloquant" }],
    },
  },
};

const QUALITE_BLOQUANTE_VENTES: Record<string, ControleQualite> = {
  ventes: {
    controle_le: "2026-11-14T10:00:00Z",
    empreinte: "abc",
    resultats: [
      { id: 1, etat: "echec", constate: "3 valeurs manquantes dans ventes.ca" },
      { id: 2, etat: "ok", constate: "plage respectée" },
    ],
  },
};

const QUALITE_AVERTISSEMENT_SEUL: Record<string, ControleQualite> = {
  ventes: {
    controle_le: "2026-11-14T10:00:00Z",
    empreinte: "abc",
    resultats: [
      { id: 1, etat: "ok", constate: "aucun manquant" },
      { id: 2, etat: "echec", constate: "2 valeurs hors plage" },
    ],
  },
};

describe("propositionsPourSource", () => {
  // Bug attrapé : seules la première automatisation est proposée, ou une automatisation d'une
  // autre source s'affiche sous `ventes`.
  it("propose deux lignes « Rejouer » sous une source attendue par deux automatisations", async () => {
    const { propositionsPourSource } = await charger();
    const liste = [
      auto("bilan-mensuel", "Bilan mensuel", { ventes: [{ nom: "ca", type: "nombre" }] }),
      auto("synthese-magasins", "Synthèse magasins", { magasins: [] }),
      auto("suivi-regional", "Suivi régional", ["ventes", "magasins"]),
    ];

    const prop = propositionsPourSource("ventes", liste);

    expect(prop.autres).toBe(0);
    expect(prop.libelleAutres).toBeNull();
    expect(prop.lignes).toEqual([
      {
        automatisationId: "bilan-mensuel",
        titre: "Bilan mensuel",
        texte: '"Bilan mensuel" utilise cette source.',
        rejouable: true,
        raisonBlocage: null,
      },
      {
        automatisationId: "suivi-regional",
        titre: "Suivi régional",
        texte: '"Suivi régional" utilise cette source.',
        rejouable: true,
        raisonBlocage: null,
      },
    ]);
  });

  // Bug attrapé : une source sans automatisation affiche une ligne vide ou un lien « et 0 autres ».
  it("ne propose rien pour une source attendue par aucune automatisation", async () => {
    const { propositionsPourSource } = await charger();

    expect(propositionsPourSource("stocks", [auto("bilan", "Bilan", { ventes: [] })])).toEqual({
      lignes: [],
      autres: 0,
      libelleAutres: null,
    });
  });

  // Bug attrapé : plafond de 3 oublié (la barre déborde), ou « et n autres » mal compté / au
  // pluriel pour 1.
  it("plafonne à 3 lignes puis rend « et n autres » au-delà", async () => {
    const { MAX_PROPOSITIONS_SOURCE, propositionsPourSource } = await charger();
    expect(MAX_PROPOSITIONS_SOURCE).toBe(3);

    const cinq = Array.from({ length: 5 }, (_, i) =>
      auto(`auto-${i + 1}`, `Support ${i + 1}`, { ventes: [] }),
    );
    const prop5 = propositionsPourSource("ventes", cinq);
    expect(prop5.lignes.map((l) => l.automatisationId)).toEqual(["auto-1", "auto-2", "auto-3"]);
    expect(prop5.autres).toBe(2);
    expect(prop5.libelleAutres).toBe("et 2 autres");

    const quatre = cinq.slice(0, 4);
    const prop4 = propositionsPourSource("ventes", quatre);
    expect(prop4.lignes).toHaveLength(3);
    expect(prop4.autres).toBe(1);
    expect(prop4.libelleAutres).toBe("et 1 autre");

    const trois = cinq.slice(0, 3);
    expect(propositionsPourSource("ventes", trois)).toMatchObject({
      autres: 0,
      libelleAutres: null,
    });
  });

  // Bug attrapé : le bouton « Rejouer » reste actif malgré un test bloquant de qualité en échec,
  // ou la raison n'est pas fournie à sa place.
  it("remplace le bouton par la raison quand un test bloquant est en échec", async () => {
    const { propositionsPourSource } = await charger();
    const liste = [auto("bilan-mensuel", "Bilan mensuel", { ventes: [] })];

    const prop = propositionsPourSource(
      "ventes",
      liste,
      QUALITE_BLOQUANTE_VENTES,
      CONTRAT_BLOQUANT,
    );

    expect(prop.lignes).toHaveLength(1);
    expect(prop.lignes[0]?.rejouable).toBe(false);
    expect(prop.lignes[0]?.raisonBlocage).toContain("3 valeurs manquantes dans ventes.ca");
  });

  // Bug attrapé : un test bloquant sur une deuxième source attendue par l'automatisation n'est
  // pas vérifié sous la première source.
  it("bloque aussi si une autre source attendue par l'automatisation a un test bloquant en échec", async () => {
    const { propositionsPourSource } = await charger();
    const liste = [auto("joint", "Bilan joint", { ventes: [], magasins: [] })];
    const qualite: Record<string, ControleQualite> = {
      ventes: { controle_le: "2026-11-14T10:00:00Z", empreinte: "a", resultats: [] },
      magasins: {
        controle_le: "2026-11-14T10:00:00Z",
        empreinte: "b",
        resultats: [{ id: 1, etat: "echec", constate: "0 lignes dans magasins" }],
      },
    };

    const prop = propositionsPourSource("ventes", liste, qualite, CONTRAT_BLOQUANT);

    expect(prop.lignes[0]?.rejouable).toBe(false);
    expect(prop.lignes[0]?.raisonBlocage).toContain("0 lignes dans magasins");
  });

  // Cas voisin où la règle se tait à raison : un avertissement non bloquant ne retire pas le
  // bouton « Rejouer ».
  it("garde le bouton actif quand seul un test d'avertissement échoue ou sans contrôle", async () => {
    const { propositionsPourSource } = await charger();
    const liste = [auto("bilan-mensuel", "Bilan mensuel", { ventes: [] })];

    const avertissement = propositionsPourSource(
      "ventes",
      liste,
      QUALITE_AVERTISSEMENT_SEUL,
      CONTRAT_BLOQUANT,
    );
    expect(avertissement.lignes[0]).toMatchObject({ rejouable: true, raisonBlocage: null });

    const sansControle = propositionsPourSource("ventes", liste, {}, CONTRAT_BLOQUANT);
    expect(sansControle.lignes[0]).toMatchObject({ rejouable: true, raisonBlocage: null });
  });
});

describe("bandeauRejeuSupport", () => {
  // Bug attrapé : le bandeau ne s'affiche pas alors que `sources_plus_recentes` vaut `true`, ou
  // affiche un autre texte.
  it("propose de rejouer dans l'en-tête quand les sources de l'automatisation sont plus récentes", async () => {
    const { bandeauRejeuSupport } = await charger();
    const liste = [
      auto("bilan-mensuel", "Bilan mensuel", { ventes: [] }, { sources_plus_recentes: true }),
    ];

    expect(
      bandeauRejeuSupport({ support: "bilan-mensuel", automatisation: "bilan-mensuel" }, liste),
    ).toEqual({
      automatisationId: "bilan-mensuel",
      texte: "Données plus récentes disponibles.",
      rejouable: true,
      raisonBlocage: null,
    });
  });

  // Cas voisin où la règle se tait à raison : aucune source plus récente, ou support non issu
  // d'une automatisation.
  it("rend null quand les sources sont à jour ou sans automatisation correspondante", async () => {
    const { bandeauRejeuSupport } = await charger();
    const aJour = [
      auto("bilan-mensuel", "Bilan mensuel", { ventes: [] }, { sources_plus_recentes: false }),
    ];

    expect(
      bandeauRejeuSupport({ support: "bilan-mensuel", automatisation: "bilan-mensuel" }, aJour),
    ).toBeNull();
    expect(bandeauRejeuSupport({ support: "autre" }, aJour)).toBeNull();
  });

  // Bug attrapé : dans l'en-tête du support, le test bloquant n'est pas vérifié (seule la barre
  // de sources le vérifiait).
  it("remplace le bouton du bandeau par la raison quand un test bloquant échoue", async () => {
    const { bandeauRejeuSupport } = await charger();
    const liste = [
      auto("bilan-mensuel", "Bilan mensuel", { ventes: [] }, { sources_plus_recentes: true }),
    ];

    const bandeau = bandeauRejeuSupport(
      { support: "bilan-mensuel", automatisation: "bilan-mensuel" },
      liste,
      QUALITE_BLOQUANTE_VENTES,
      CONTRAT_BLOQUANT,
    );

    expect(bandeau?.rejouable).toBe(false);
    expect(bandeau?.raisonBlocage).toContain("3 valeurs manquantes dans ventes.ca");
  });
});
