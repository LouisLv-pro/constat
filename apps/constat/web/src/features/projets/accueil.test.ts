import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";

// Spec 45 : accueil du premier lancement (liste de contrôle, exemple, dépôt d'un fichier).
//
// Formes fixées par ces tests (la spec ne les nomme pas). Module pur `accueil.ts` :
// - `TOUT_EST_PRET` : « Tout est prêt » ;
// - `resumerControles(controles)` : `{ message, deplies }`. `message` vaut `TOUT_EST_PRET` quand
//   tout est `ok`, sinon `null` ; `deplies` : les contrôles dont l'état n'est pas `ok`, dans
//   l'ordre reçu, tels quels (avec `detail` et `remede`) ;
// - `etatDesActions(controles)` : `{ exemple, depot, raison }`. `exemple` et `depot` sont faux dès
//   qu'un contrôle `requis` est en `erreur` ; `raison` (texte) nomme alors ce contrôle et son
//   remède ; sinon `raison` vaut `null` ;
// - `chargerDiagnostic()` : `{ statut: "ok", controles }`, ou, si l'agent ne répond pas,
//   `{ statut: "injoignable", message: "L'agent ne répond pas", remede }` (jamais une liste vide) ;
//   Le résumé porte aussi `ok` (les contrôles `ok`, dans l'ordre reçu) et `resumeOk` : quand au
//   moins un contrôle n'est pas `ok` et qu'au moins un l'est, une ligne repliée qui nomme les
//   contrôles `ok` (leurs libellés, séparés par des virgules) ; sinon `null` ;
// - `deposerSurAccueil(fichiers)` : le premier fichier passe par `creerDepuisFichier` (le serveur
//   crée le projet, y dépose la source, et le retire si le dépôt échoue), les suivants par
//   `deposerSources` dans le projet créé. Rend `{ projet: FicheProjet, comptes }`, un compte par
//   fichier. Aucun fichier au format accepté (.csv .tsv .xlsx .parquet) : rejette avec « Format
//   non pris en charge… » avant tout appel à l'agent. Le premier fichier refusé par l'agent :
//   rejette avec sa raison, sans autre appel (aucun projet n'existe). Un classeur à plusieurs
//   feuilles n'est pas un refus : le projet est rendu, avec un compte `ajoute: false` qui porte
//   `feuilles` (l'interface ouvre le choix).
// Dans `lib/projets.ts` : `diagnostiquer()` (action `diagnostiquer`, sans projet), `creerExemple()`
// (action `creer_exemple`) et `creerDepuisFichier(fichier)` (action `creer_depuis_fichier`, entrée
// `nom_fichier` et `contenu_b64`, sans `projet` ni `nom`) : rend `{ projet, source }`, où `source`
// est ce que rend `ajouter_source` (profil, ou `feuille_a_choisir`).
// Chargés à l'exécution : tant que les modules manquent, chaque test échoue, pas la compilation.

type Etat = "ok" | "attention" | "erreur";

interface Controle {
  id: string;
  libelle: string;
  etat: Etat;
  detail: string;
  remede: string;
  requis: boolean;
}

interface ModuleAccueil {
  TOUT_EST_PRET: string;
  resumerControles: (controles: Controle[]) => {
    message: string | null;
    deplies: Controle[];
    ok: Controle[];
    resumeOk: string | null;
  };
  etatDesActions: (controles: Controle[]) => {
    exemple: boolean;
    depot: boolean;
    raison: string | null;
  };
  chargerDiagnostic: () => Promise<
    | { statut: "ok"; controles: Controle[] }
    | { statut: "injoignable"; message: string; remede: string }
  >;
  deposerSurAccueil: (fichiers: File[]) => Promise<{
    projet: { id: string; nom: string };
    comptes: { fichier: string; ajoute: boolean; message: string; feuilles?: unknown[] }[];
  }>;
}

const CHEMIN = "./accueil";

async function charger(): Promise<ModuleAccueil> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleAccueil>;
  return module as ModuleAccueil;
}

function controle(id: string, etat: Etat, requis: boolean, remede = ""): Controle {
  return { id, libelle: `Contrôle ${id}`, etat, detail: `detail ${id}`, remede, requis };
}

const TOUT_OK: Controle[] = [
  controle("donnees", "ok", true),
  controle("jev", "ok", false),
  controle("cle_modele", "ok", false),
  controle("duckdb", "ok", true),
];

/** Client simulé : une réponse (ou un rejet) du graphe `projet` par appel, dans l'ordre. */
function clientSimule(...sorties: unknown[]) {
  const wait = vi.fn();
  for (const sortie of sorties) {
    if (sortie instanceof Error) wait.mockRejectedValueOnce(sortie);
    else wait.mockResolvedValueOnce(sortie);
  }
  projets.definirClient({ runs: { wait } });
  return wait;
}

function entrees(wait: ReturnType<typeof vi.fn>): { action: string; [cle: string]: unknown }[] {
  return wait.mock.calls.map((appel) => (appel[2] as { input: { action: string } }).input);
}

afterEach(() => projets.definirClient(undefined));

describe("liste de contrôle", () => {
  it("affiche « Tout est prêt » et ne déplie rien quand tout est ok", async () => {
    // Bug attrapé : une ligne par contrôle même quand tout va bien (écran encombré au premier
    // lancement réussi), ou message absent.
    const { resumerControles, TOUT_EST_PRET } = await charger();

    const resume = resumerControles(TOUT_OK);

    expect(TOUT_EST_PRET).toBe("Tout est prêt");
    expect(resume.message).toBe("Tout est prêt");
    expect(resume.deplies).toEqual([]);
  });

  it("déplie un contrôle en erreur avec son remède et ne dit pas « Tout est prêt »", async () => {
    // Bug attrapé : l'erreur est résumée en une ligne sans remède, ou masquée par « Tout est prêt ».
    const { resumerControles } = await charger();
    const duckdb = controle("duckdb", "erreur", true, "Réinstalle l'agent (uv sync).");

    const resume = resumerControles([TOUT_OK[0]!, duckdb, TOUT_OK[2]!]);

    expect(resume.message).toBeNull();
    expect(resume.deplies).toEqual([duckdb]);
    expect(resume.deplies[0]?.remede).toBe("Réinstalle l'agent (uv sync).");
  });

  it("déplie aussi un contrôle en attention, dans l'ordre reçu, et laisse les ok repliés", async () => {
    // Bug attrapé : seules les erreurs sont dépliées : « Clé de modèle : manquante » disparaît.
    const { resumerControles } = await charger();
    const cle = controle("cle_modele", "attention", false, "Pose la clé dans Paramètres.");
    const traces = controle("traces", "attention", false, "Facultatif.");

    const resume = resumerControles([TOUT_OK[0]!, cle, TOUT_OK[1]!, traces]);

    expect(resume.deplies.map((c) => c.id)).toEqual(["cle_modele", "traces"]);
    expect(resume.message).toBeNull();
  });

  it("garde les contrôles ok visibles en une ligne repliée quand un autre ne l'est pas", async () => {
    // Bug attrapé : les contrôles ok disparaissent dès qu'un seul échoue : l'utilisateur ne sait
    // plus ce qui marche.
    const { resumerControles } = await charger();
    const duckdb = controle("duckdb", "erreur", true, "Réinstalle l'agent.");

    const resume = resumerControles([TOUT_OK[0]!, duckdb, TOUT_OK[2]!]);

    expect(resume.ok.map((c) => c.id)).toEqual(["donnees", "cle_modele"]);
    expect(resume.resumeOk).toBe("Contrôle donnees, Contrôle cle_modele");
    expect(resume.deplies.map((c) => c.id)).toEqual(["duckdb"]);
  });

  it("n'ajoute pas de ligne repliée quand tout est ok ou quand rien n'est ok", async () => {
    // Bug attrapé : une ligne « Tout est prêt » doublée d'une ligne de résumé, ou une ligne
    // repliée vide quand aucun contrôle n'est ok.
    const { resumerControles } = await charger();

    expect(resumerControles(TOUT_OK).resumeOk).toBeNull();
    const aucunOk = resumerControles([controle("jev", "attention", false, "Pose la clé.")]);
    expect(aucunOk.ok).toEqual([]);
    expect(aucunOk.resumeOk).toBeNull();
  });

  it("traite une liste vide sans la confondre avec un agent injoignable", async () => {
    // Cas vide : rien à déplier, rien ne casse.
    const { resumerControles } = await charger();

    expect(resumerControles([]).deplies).toEqual([]);
  });
});

describe("actions de l'accueil", () => {
  it("désactive l'exemple et le dépôt quand un contrôle requis est en erreur, et dit pourquoi", async () => {
    // Bug attrapé : on laisse déposer un fichier alors que DuckDB ou le dossier est en panne.
    const { etatDesActions } = await charger();
    const donnees = {
      ...controle("donnees", "erreur", true, "Libère de la place ou change les droits."),
      libelle: "Dossier des données",
    };

    const etat = etatDesActions([donnees, TOUT_OK[1]!]);

    expect(etat.exemple).toBe(false);
    expect(etat.depot).toBe(false);
    expect(etat.raison).toContain("Dossier des données");
    expect(etat.raison).toContain("Libère de la place ou change les droits.");
  });

  it("garde tout actif quand seule la clé de modèle manque", async () => {
    // Bug attrapé : une clé manquante bloque le dépôt, alors qu'on peut déposer, documenter et
    // rejouer sans modèle.
    const { etatDesActions } = await charger();
    const cle = controle("cle_modele", "attention", false, "Pose la clé.");

    expect(etatDesActions([...TOUT_OK.slice(0, 2), cle])).toEqual({
      exemple: true,
      depot: true,
      raison: null,
    });
  });

  it("garde tout actif pour un contrôle non requis en erreur et pour un requis en attention", async () => {
    // Bug attrapé : le blocage suit l'état seul ou l'exigence seule, au lieu des deux.
    const { etatDesActions } = await charger();

    const nonRequisEnErreur = etatDesActions([controle("jev", "erreur", false, "Pose la clé.")]);
    const requisEnAttention = etatDesActions([
      controle("duckdb", "attention", true, "Mets à jour."),
    ]);

    expect(nonRequisEnErreur.exemple && nonRequisEnErreur.depot).toBe(true);
    expect(requisEnAttention.exemple && requisEnAttention.depot).toBe(true);
  });

  it("désactive les deux actions dès qu'un seul des contrôles requis est en erreur", async () => {
    // Bug attrapé : seul le premier contrôle requis est regardé.
    const { etatDesActions } = await charger();

    const etat = etatDesActions([
      controle("donnees", "ok", true),
      controle("jev", "ok", false),
      controle("duckdb", "erreur", true, "Réinstalle l'agent."),
    ]);

    expect(etat.exemple).toBe(false);
    expect(etat.depot).toBe(false);
  });
});

describe("agent injoignable", () => {
  it("affiche le message dédié avec un remède, pas une liste vide", async () => {
    // Bug attrapé : l'échec de l'appel est avalé et l'accueil montre « Tout est prêt » (liste vide).
    const { chargerDiagnostic } = await charger();
    clientSimule(new Error("fetch failed"));

    const etat = await chargerDiagnostic();

    expect(etat.statut).toBe("injoignable");
    if (etat.statut !== "injoignable") return;
    expect(etat.message).toBe("L'agent ne répond pas");
    expect(etat.remede.trim()).not.toBe("");
    expect("controles" in etat).toBe(false);
  });

  it("rend les contrôles quand l'agent répond", async () => {
    // Bug attrapé : un agent qui répond est pris pour injoignable (mauvaise action appelée).
    const { chargerDiagnostic } = await charger();
    const wait = clientSimule({ ok: true, erreur: null, resultat: TOUT_OK });

    const etat = await chargerDiagnostic();

    expect(etat).toEqual({ statut: "ok", controles: TOUT_OK });
    expect(entrees(wait)).toEqual([{ action: "diagnostiquer" }]);
  });
});

describe("appels de lib/projets.ts", () => {
  it("diagnostiquer et creerExemple appellent leur action, sans projet", async () => {
    // Bug attrapé : action mal nommée, ou `projet` exigé (il n'y en a pas encore).
    const fiche = { id: "exemple-ventes", nom: "Exemple : ventes", cree_le: "2026-12-06" };
    const wait = clientSimule(
      { ok: true, erreur: null, resultat: TOUT_OK },
      { ok: true, erreur: null, resultat: fiche },
    );
    const lib = projets as unknown as Record<string, () => Promise<unknown>>;
    expect(lib.diagnostiquer, "lib/projets.ts doit exporter diagnostiquer").toBeTypeOf("function");
    expect(lib.creerExemple, "lib/projets.ts doit exporter creerExemple").toBeTypeOf("function");

    expect(await lib.diagnostiquer!()).toEqual(TOUT_OK);
    expect(await lib.creerExemple!()).toEqual(fiche);

    expect(entrees(wait)).toEqual([{ action: "diagnostiquer" }, { action: "creer_exemple" }]);
  });
});

describe("creerDepuisFichier (lib/projets.ts)", () => {
  it("appelle l'action creer_depuis_fichier avec le fichier, sans projet ni nom, et rend projet et source", async () => {
    // Bug attrapé : on retombe sur `creer` puis `ajouter_source` (deux appels, projet laissé
    // vide si le second échoue), ou le nom est calculé côté interface.
    const fiche = { id: "ventes-2026", nom: "Ventes 2026", cree_le: "2026-12-06T10:00:00+00:00" };
    const profil = { table: "ventes_2026", fichier: "Ventes 2026.csv", lignes: 1, colonnes: [] };
    const wait = clientSimule({
      ok: true,
      erreur: null,
      resultat: { projet: fiche, source: profil },
    });
    const lib = projets as unknown as Record<string, (f: File) => Promise<unknown>>;
    expect(lib.creerDepuisFichier, "lib/projets.ts doit exporter creerDepuisFichier").toBeTypeOf(
      "function",
    );

    const resultat = await lib.creerDepuisFichier!(
      new File(["ville,ca\nParis,420\n"], "Ventes 2026.csv", { type: "text/csv" }),
    );

    expect(resultat).toEqual({ projet: fiche, source: profil });
    const appels = entrees(wait);
    expect(appels).toHaveLength(1);
    expect(appels[0]).toMatchObject({
      action: "creer_depuis_fichier",
      nom_fichier: "Ventes 2026.csv",
    });
    expect(typeof appels[0]?.contenu_b64).toBe("string");
    expect(appels[0]).not.toHaveProperty("projet");
    expect(appels[0]).not.toHaveProperty("nom");
  });
});

describe("déposer un fichier sur l'accueil", () => {
  const FICHE = { id: "ventes-2", nom: "Ventes 2026", cree_le: "2026-12-06T10:00:00+00:00" };
  const PROFIL = { table: "ventes_2026", fichier: "Ventes 2026.csv", lignes: 1, colonnes: [] };
  const ok = (resultat: unknown) => ({ ok: true, erreur: null, resultat });
  const creation = ok({ projet: FICHE, source: PROFIL });
  const FEUILLES = [
    { nom: "Janvier", lignes: 10, colonnes: 3 },
    { nom: "Février", lignes: 12, colonnes: 3 },
  ];

  function fichier(nom: string): File {
    return new File(["ville,ca\nParis,420\n"], nom, { type: "text/csv" });
  }

  it("crée le projet par une seule action serveur, puis rend la fiche à ouvrir", async () => {
    // Bug attrapé : projet créé puis source déposée en deux appels (un refus laisserait un
    // projet vide), ou source déposée dans un autre projet que celui créé (l'id peut porter un
    // suffixe).
    const { deposerSurAccueil } = await charger();
    const wait = clientSimule(creation);

    const resultat = await deposerSurAccueil([fichier("Ventes 2026.csv")]);

    const appels = entrees(wait);
    expect(appels.map((a) => a.action)).toEqual(["creer_depuis_fichier"]);
    expect(appels[0]).toMatchObject({ nom_fichier: "Ventes 2026.csv" });
    expect(resultat.projet).toEqual(FICHE);
    expect(resultat.comptes.map((c) => c.ajoute)).toEqual([true]);
  });

  it("accepte une extension en majuscules", async () => {
    // Bug attrapé : contrôle de l'extension sensible à la casse (VENTES.CSV refusé à tort).
    const { deposerSurAccueil } = await charger();
    const wait = clientSimule(creation);

    await deposerSurAccueil([fichier("VENTES.CSV")]);

    expect(entrees(wait).map((a) => a.action)).toEqual(["creer_depuis_fichier"]);
  });

  it("crée un seul projet, par le premier fichier, et dépose les suivants dans ce projet", async () => {
    // Bug attrapé : un projet par fichier déposé, ou les suivants déposés ailleurs.
    const { deposerSurAccueil } = await charger();
    const wait = clientSimule(creation, ok(PROFIL), ok(PROFIL));

    const resultat = await deposerSurAccueil([
      fichier("premier.csv"),
      fichier("second.csv"),
      fichier("troisieme.tsv"),
    ]);

    const appels = entrees(wait);
    expect(appels.map((a) => a.action)).toEqual([
      "creer_depuis_fichier",
      "ajouter_source",
      "ajouter_source",
    ]);
    expect(appels[0]).toMatchObject({ nom_fichier: "premier.csv" });
    expect(appels.slice(1).map((a) => [a.projet, a.nom_fichier])).toEqual([
      ["ventes-2", "second.csv"],
      ["ventes-2", "troisieme.tsv"],
    ]);
    expect(resultat.projet).toEqual(FICHE);
    expect(resultat.comptes).toHaveLength(3);
  });

  it("garde le projet quand un fichier suivant est refusé et le dit dans le compte rendu", async () => {
    // Bug attrapé : le refus d'un deuxième fichier annule le projet déjà créé par le premier.
    const { deposerSurAccueil } = await charger();
    clientSimule(creation, { ok: false, erreur: "Le fichier est vide.", resultat: null });

    const resultat = await deposerSurAccueil([fichier("premier.csv"), fichier("vide.csv")]);

    expect(resultat.projet).toEqual(FICHE);
    expect(resultat.comptes.map((c) => c.ajoute)).toEqual([true, false]);
    expect(resultat.comptes[1]?.message).toBe("Le fichier est vide.");
  });

  it("ne crée aucun projet pour un fichier de format refusé", async () => {
    // Bug attrapé : le projet est créé avant de savoir que le fichier sera refusé : l'accueil
    // se remplit de projets vides.
    const { deposerSurAccueil } = await charger();
    const wait = clientSimule();

    await expect(deposerSurAccueil([fichier("rapport.pdf")])).rejects.toThrow(
      /Format non pris en charge/,
    );
    await expect(deposerSurAccueil([fichier("ancien.xls")])).rejects.toThrow(
      /Format non pris en charge/,
    );

    expect(wait).not.toHaveBeenCalled();
  });

  it("ne crée rien et ne plante pas quand aucun fichier n'est déposé", async () => {
    // Cas vide : un glisser-déposer de texte ou de dossier donne une liste vide.
    const { deposerSurAccueil } = await charger();
    const wait = clientSimule();

    await expect(deposerSurAccueil([])).rejects.toThrow();

    expect(wait).not.toHaveBeenCalled();
  });

  it("rejette avec la raison de l'agent quand il refuse le fichier, sans autre appel", async () => {
    // Bug attrapé : un refus de l'agent (fichier vide, illisible) est avalé, ou suivi d'un
    // `ajouter_source`/`ouvrir` sur un projet qui n'existe plus (le serveur l'a retiré).
    const { deposerSurAccueil } = await charger();
    const wait = clientSimule({ ok: false, erreur: "Le fichier est vide.", resultat: null });

    await expect(deposerSurAccueil([fichier("vide.csv"), fichier("b.csv")])).rejects.toThrow(
      "Le fichier est vide.",
    );

    expect(entrees(wait).map((a) => a.action)).toEqual(["creer_depuis_fichier"]);
  });

  it("rend le projet et les feuilles à choisir pour un classeur à plusieurs feuilles", async () => {
    // Spec 21 : ce n'est pas un refus (`feuille_a_choisir`, rien d'écrit dans la source). Bug
    // attrapé : le classeur est traité en refus (projet perdu), ou compté « ajouté » alors que
    // l'interface doit ouvrir le choix des feuilles.
    const { deposerSurAccueil } = await charger();
    clientSimule(ok({ projet: FICHE, source: { etat: "feuille_a_choisir", feuilles: FEUILLES } }));

    const resultat = await deposerSurAccueil([fichier("classeur.xlsx")]);

    expect(resultat.projet).toEqual(FICHE);
    expect(resultat.comptes).toHaveLength(1);
    expect(resultat.comptes[0]?.ajoute).toBe(false);
    expect(resultat.comptes[0]?.feuilles).toEqual(FEUILLES);
  });
});
