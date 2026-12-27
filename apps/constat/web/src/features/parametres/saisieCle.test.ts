import { readdirSync, readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AGENT_URL } from "@/lib/agent";
import { ErreurProjet } from "@/lib/projets";

// Spec 59 : clés depuis l'app. Sans DOM de test, la rubrique est éprouvée par ses fonctions pures
// et par son transport, chargés à l'exécution : tant qu'ils manquent, chaque test échoue, pas la
// compilation.
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - `lib/cles.ts` gagne `enregistrerCle(nom, valeur)` et `retirerCle(nom)` : `fetch` vers
//   `${AGENT_URL}/constat/cles/${nom}`, `PUT` avec le corps JSON `{"valeur": ...}` ou `DELETE`.
//   Ils rendent `{presente, source, fin}` ; un refus de la route lève une `ErreurProjet` dont le
//   message est le champ `erreur` de la réponse ; un serveur injoignable lève une `ErreurProjet`
//   `injoignable`.
// - `features/parametres/saisieCle.ts`, module pur :
//   - `ligneCle(cle)` reçoit une clé de l'action `reglages` (`nom`, `role`, `presente`, `source`,
//     `fin`) et rend `{fournisseur, role, etat, source, fin, actions}` : `source` vaut
//     « trousseau », « environnement » ou `""` ; `fin` vaut « … » suivi des quatre caractères,
//     ou `""` ; `actions` liste, dans l'ordre, « Ajouter » ou « Remplacer », « Tester » (clé de
//     modèle en place), « Retirer » (clé du trousseau) ;
//   - `enregistrerSaisie(cle, valeur, { enregistrer, tester })` enregistre, puis teste une clé de
//     modèle, et rend `{champ, cle, test, erreur, avis}` : `champ` est le contenu du champ après
//     coup (toujours vide), `test` le statut affiché sur la ligne (`StatutTest` de `testCle.ts`)
//     ou `null`, `erreur` le message du refus (affiché en `role="alert"`) ou `null`, `avis` le
//     texte « prise en compte au prochain démarrage du serveur » pour une clé sans test.

type Source = "trousseau" | "environnement" | null;

interface CleRubrique {
  nom: string;
  role: string;
  presente: boolean;
  source: Source;
  fin: string | null;
}

interface EtatCle {
  presente: boolean;
  source: Source;
  fin: string | null;
}

interface ResultatTest {
  etat: "prete" | "refusee" | "erreur" | "non_testee" | "refuse";
  teste_le: string | null;
  message: string;
  rejets: string[];
}

interface LigneCle {
  fournisseur: string;
  role: string;
  etat: string;
  source: string;
  fin: string;
  actions: string[];
}

interface ResultatSaisie {
  champ: string;
  cle: EtatCle | null;
  test: { etat: string; teste_le: string | null; message: string } | null;
  erreur: string | null;
  avis: string | null;
}

interface Dependances {
  enregistrer: (nom: string, valeur: string) => Promise<EtatCle>;
  tester: (nom: string) => Promise<ResultatTest>;
}

interface ModuleSaisie {
  ligneCle: (cle: CleRubrique) => LigneCle;
  enregistrerSaisie: (
    cle: CleRubrique,
    valeur: string,
    dependances: Dependances,
  ) => Promise<ResultatSaisie>;
}

interface ModuleCles {
  enregistrerCle: (nom: string, valeur: string) => Promise<EtatCle>;
  retirerCle: (nom: string) => Promise<EtatCle>;
}

const CHEMIN_SAISIE = "./saisieCle";
const CHEMIN_CLES = "../../lib/cles";

async function saisie(): Promise<ModuleSaisie> {
  const module = (await import(/* @vite-ignore */ CHEMIN_SAISIE)) as Partial<ModuleSaisie>;
  expect(typeof module.ligneCle).toBe("function");
  expect(typeof module.enregistrerSaisie).toBe("function");
  return module as ModuleSaisie;
}

async function transport(): Promise<ModuleCles> {
  const module = (await import(/* @vite-ignore */ CHEMIN_CLES)) as Partial<ModuleCles>;
  expect(typeof module.enregistrerCle).toBe("function");
  expect(typeof module.retirerCle).toBe("function");
  return module as ModuleCles;
}

const VALEUR = "sk-or-v1-QzxKmwJhpTrbVfy4f2a";

const cle = (
  nom: string,
  role: string,
  source: Source,
  fin: string | null = source ? "4f2a" : null,
): CleRubrique => ({ nom, role, presente: source !== null, source, fin });

const CINQ: CleRubrique[] = [
  cle("OPENROUTER_API_KEY", "modèle", null),
  cle("ANTHROPIC_API_KEY", "modèle", "trousseau"),
  cle("DEEPSEEK_API_KEY", "modèle", "environnement", "9b7c"),
  cle("TYPESAFE_API_KEY", "décisions typées", "trousseau", "1d3e"),
  cle("LANGSMITH_API_KEY", "traces", null),
];

const PRETE: ResultatTest = {
  etat: "prete",
  teste_le: "2026-12-13T10:00:00Z",
  message: "Clé acceptée par le fournisseur.",
  rejets: [],
};

function reponseJson(statut: number, corps: unknown): Response {
  return new Response(JSON.stringify(corps), {
    status: statut,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("rubrique Clés : lignes (spec 59)", () => {
  // Spec 72 : la rubrique Clés devient « Services » et ne garde que TypeSafe et LangSmith ; les
  // clés de modèle vivent dans les cartes de Fournisseurs (`fournisseurs.test.ts`). Forme fixée :
  // `saisieCle.ts` gagne `clesServices(cles)`, les clés de la rubrique, dans l'ordre reçu.
  // Bug attrapé : une clé de modèle reste dans Services, l'ordre change, ou la source et la fin ne
  // s'affichent pas (l'utilisateur ne sait pas quelle clé est en usage).
  it("montre les deux clés de Services avec fournisseur, rôle, source et fin", async () => {
    const module = (await saisie()) as ModuleSaisie & {
      clesServices?: (cles: CleRubrique[]) => CleRubrique[];
    };
    expect(typeof module.clesServices).toBe("function");

    const lignes = module.clesServices!(CINQ).map(module.ligneCle);

    expect(lignes.map((l) => l.fournisseur)).toEqual(["TypeSafe", "LangSmith"]);
    expect(lignes.map((l) => l.role)).toEqual(["décisions typées", "traces"]);
    expect(lignes.map((l) => l.source)).toEqual(["trousseau", ""]);
    expect(lignes.map((l) => l.fin)).toEqual(["…1d3e", ""]);
    expect(lignes[1]?.etat).toBe("absente");
  });

  // Bug attrapé : « Retirer » proposé pour une clé du `.env` (le retrait n'y peut rien) ;
  // « Tester » proposé pour une clé absente ou pour Jev et LangSmith ; « Ajouter » pour une clé
  // déjà posée.
  it("ne propose « Retirer » que pour une clé du trousseau, « Tester » que pour une clé de modèle en place", async () => {
    const { ligneCle } = await saisie();

    expect(CINQ.map((c) => ligneCle(c).actions)).toEqual([
      ["Ajouter"],
      ["Remplacer", "Tester", "Retirer"],
      ["Remplacer", "Tester"],
      ["Remplacer", "Retirer"],
      ["Ajouter"],
    ]);
  });
});

describe("rubrique Clés : enregistrer (spec 59)", () => {
  // Bug attrapé : le test part avant la fin de l'enregistrement (il éprouve l'ancienne clé), ou
  // le champ garde la valeur après l'envoi.
  it("envoie la valeur, vide le champ, puis teste une clé de modèle et rend son résultat", async () => {
    const { enregistrerSaisie } = await saisie();
    const ordre: string[] = [];
    const enregistrer = vi.fn(async (nom: string) => {
      ordre.push(`enregistrer:${nom}`);
      return { presente: true, source: "trousseau" as const, fin: "4f2a" };
    });
    const tester = vi.fn(async (nom: string) => {
      ordre.push(`tester:${nom}`);
      return PRETE;
    });

    const resultat = await enregistrerSaisie(CINQ[0]!, VALEUR, { enregistrer, tester });

    expect(enregistrer).toHaveBeenCalledWith("OPENROUTER_API_KEY", VALEUR);
    expect(ordre).toEqual(["enregistrer:OPENROUTER_API_KEY", "tester:OPENROUTER_API_KEY"]);
    expect(resultat.champ).toBe("");
    expect(resultat.erreur).toBeNull();
    expect(resultat.cle).toEqual({ presente: true, source: "trousseau", fin: "4f2a" });
    expect(resultat.test).toEqual({
      etat: "prete",
      teste_le: "2026-12-13T10:00:00Z",
      message: "Clé acceptée par le fournisseur.",
    });
  });

  // Bug attrapé : une clé refusée par le fournisseur est présentée comme une erreur
  // d'enregistrement (alors qu'elle reste enregistrée et doit être remplacée ou retirée).
  it("garde la clé enregistrée et affiche « refusée » quand le fournisseur la refuse", async () => {
    const { enregistrerSaisie } = await saisie();
    const refusee: ResultatTest = {
      etat: "refusee",
      teste_le: "2026-12-13T10:00:00Z",
      message: "Clé refusée par le fournisseur.",
      rejets: [],
    };

    const resultat = await enregistrerSaisie(CINQ[0]!, VALEUR, {
      enregistrer: async () => ({ presente: true, source: "trousseau", fin: "4f2a" }),
      tester: async () => refusee,
    });

    expect(resultat.erreur).toBeNull();
    expect(resultat.cle?.source).toBe("trousseau");
    expect(resultat.test?.etat).toBe("refusee");
  });

  // Bug attrapé : un appel au modèle part pour la clé de Jev (coût pour rien, erreur trompeuse), ou la
  // ligne laisse croire que la clé sert tout de suite. Celle de LangSmith, si (spec 108).
  it("enregistre TYPESAFE_API_KEY sans test et dit qu'elle sert au prochain démarrage", async () => {
    const { enregistrerSaisie } = await saisie();
    const tester = vi.fn(async () => PRETE);

    const resultat = await enregistrerSaisie(
      cle("TYPESAFE_API_KEY", "décisions typées", null),
      VALEUR,
      {
        enregistrer: async () => ({ presente: true, source: "trousseau", fin: "4f2a" }),
        tester,
      },
    );

    expect(tester).not.toHaveBeenCalled();
    expect(resultat.test).toBeNull();
    expect(resultat.champ).toBe("");
    expect(resultat.avis).toContain("prise en compte au prochain démarrage du serveur");
  });

  // Bug attrapé : un refus de la route (valeur trop courte, trousseau indisponible) laisse la
  // valeur dans le champ, lance quand même le test, ou affiche un message qui répète la clé.
  it("affiche le refus de la route, vide le champ et ne lance pas le test", async () => {
    const { enregistrerSaisie } = await saisie();
    const tester = vi.fn(async () => PRETE);
    const message =
      "Trousseau du système indisponible sur ce poste. Posez la clé dans le fichier d'environnement.";

    const resultat = await enregistrerSaisie(CINQ[0]!, VALEUR, {
      enregistrer: async () => {
        throw new ErreurProjet(message);
      },
      tester,
    });

    expect(resultat.erreur).toBe(message);
    expect(resultat.champ).toBe("");
    expect(resultat.test).toBeNull();
    expect(tester).not.toHaveBeenCalled();
  });
});

describe("transport des clés (spec 59, décision 0018)", () => {
  // Bug attrapé : la clé part par un run du graphe `projet` (elle finirait dans les points de
  // reprise et LangSmith) au lieu de la route à part, ou dans l'adresse au lieu du corps.
  it("envoie la valeur à la route par un PUT au corps JSON et rend l'état", async () => {
    const { enregistrerCle } = await transport();
    const fetch = vi.fn(async () =>
      reponseJson(200, { presente: true, source: "trousseau", fin: "4f2a" }),
    );
    vi.stubGlobal("fetch", fetch);

    const etat = await enregistrerCle("OPENROUTER_API_KEY", VALEUR);

    expect(etat).toEqual({ presente: true, source: "trousseau", fin: "4f2a" });
    expect(fetch).toHaveBeenCalledTimes(1);
    const [adresse, options] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(adresse).toBe(`${AGENT_URL}/constat/cles/OPENROUTER_API_KEY`);
    expect(adresse).not.toContain(VALEUR);
    expect(options.method).toBe("PUT");
    expect(JSON.parse(String(options.body))).toEqual({ valeur: VALEUR });
  });

  // Bug attrapé : le retrait part en PUT d'une valeur vide, ou vers une autre adresse.
  it("retire une clé par un DELETE sans corps", async () => {
    const { retirerCle } = await transport();
    const fetch = vi.fn(async () =>
      reponseJson(200, { presente: true, source: "environnement", fin: "9b7c" }),
    );
    vi.stubGlobal("fetch", fetch);

    const etat = await retirerCle("DEEPSEEK_API_KEY");

    expect(etat).toEqual({ presente: true, source: "environnement", fin: "9b7c" });
    const [adresse, options] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(adresse).toBe(`${AGENT_URL}/constat/cles/DEEPSEEK_API_KEY`);
    expect(options.method).toBe("DELETE");
    expect(options.body ?? null).toBeNull();
  });

  // Bug attrapé : un refus de la route (422, 503) est lu comme un succès, ou son message est
  // remplacé par un texte générique qui ne dit pas quoi faire.
  it.each([
    [422, "Clé refusée : de 8 à 512 caractères, sans espace ni saut de ligne."],
    [
      503,
      "Trousseau du système indisponible sur ce poste. Posez la clé dans le fichier d'environnement.",
    ],
  ])("lève le message `erreur` d'un refus %i", async (statut, message) => {
    const { enregistrerCle } = await transport();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => reponseJson(statut, { erreur: message })),
    );

    await expect(enregistrerCle("OPENROUTER_API_KEY", VALEUR)).rejects.toThrow(message);
    await expect(enregistrerCle("OPENROUTER_API_KEY", VALEUR)).rejects.toBeInstanceOf(ErreurProjet);
  });

  // Bug attrapé : l'échec du réseau remonte l'erreur brute, ou un message qui cite la requête
  // (et donc la clé).
  it("signale un serveur injoignable sans répéter la valeur", async () => {
    const { enregistrerCle } = await transport();
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError(`Failed to fetch ${VALEUR}`);
      }),
    );

    const erreur = await enregistrerCle("OPENROUTER_API_KEY", VALEUR).then(
      () => null,
      (e: unknown) => e,
    );

    expect(erreur).toBeInstanceOf(ErreurProjet);
    expect((erreur as ErreurProjet).injoignable).toBe(true);
    expect((erreur as ErreurProjet).message).not.toContain(VALEUR.slice(-8));
  });
});

describe("la valeur saisie n'est gardée nulle part (spec 59)", () => {
  // Bug attrapé : la saisie rejoint l'état d'interface (`constat:interface:v1`) ou un brouillon,
  // et la clé reste en clair dans le `localStorage` du navigateur.
  it("n'écrit jamais la valeur dans le localStorage, ni au succès ni à l'échec", async () => {
    const { enregistrerSaisie } = await saisie();
    const contenu = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      get length() {
        return contenu.size;
      },
      key: (i: number) => [...contenu.keys()][i] ?? null,
      getItem: (k: string) => contenu.get(k) ?? null,
      setItem: (k: string, v: string) => void contenu.set(k, v),
      removeItem: (k: string) => void contenu.delete(k),
      clear: () => contenu.clear(),
    });

    await enregistrerSaisie(CINQ[0]!, VALEUR, {
      enregistrer: async () => ({ presente: true, source: "trousseau", fin: "4f2a" }),
      tester: async () => PRETE,
    });
    await enregistrerSaisie(CINQ[0]!, VALEUR, {
      enregistrer: async () => {
        throw new ErreurProjet("Clé refusée.");
      },
      tester: async () => PRETE,
    });

    for (const valeur of contenu.values()) expect(valeur).not.toContain(VALEUR.slice(-8));
  });

  // Bug attrapé : le champ de la clé passe par l'état d'interface ou les brouillons (import de
  // `etatInterface`, appel à `localStorage`), ou s'affiche en clair et se laisse remplir par le
  // navigateur. Sans DOM, le test lit le code des composants de la rubrique : tout `.tsx` de ce
  // dossier dont le nom contient « Cle » (la rubrique et ses éventuels sous-composants).
  it("la rubrique n'importe ni l'état d'interface ni les brouillons, et masque le champ", () => {
    const dossier = new URL("./", import.meta.url);
    const fichiers = readdirSync(dossier).filter((f) => /Cle.*\.tsx$/.test(f));
    const code = fichiers
      .map((f) => readFileSync(new URL(f, dossier), "utf8"))
      .join("\n")
      .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");

    expect(fichiers).toContain("RubriqueCles.tsx");
    expect(code).not.toMatch(/from\s+["'][^"']*etatInterface["']/);
    expect(code).not.toMatch(/\b(localStorage|sessionStorage)\b|ecrireBrouillon|modifierEtatLocal/);
    expect(code).toContain('type="password"');
    expect(code).toMatch(/autoComplete="(off|new-password)"/);
  });
});
