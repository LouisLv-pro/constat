import { readdirSync, readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AGENT_URL } from "@/lib/agent";
import * as projets from "@/lib/projets";
import * as rubriques from "./rubriques";

// Spec 72 : rubrique Fournisseurs, boîte d'ajout, rubrique Services. Sans DOM de test, la
// rubrique est éprouvée par ses fonctions pures et son transport, chargés à l'exécution : tant
// qu'ils manquent, chaque test échoue, pas la compilation.
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - `features/parametres/fournisseurs.ts`, module pur :
//   - `rubriqueFournisseurs(cartes)` reçoit les cartes de `lister_fournisseurs` et rend
//     `{cartes, encadre, bouton}` : les cartes affichées (natifs, préréglages, personnalisés,
//     fichier ; ordre reçu gardé à l'intérieur), l'encadré de la rubrique vide (sinon `null`) et
//     le libellé du bouton principal ;
//   - une carte affichée : `{id, nom, mention, etat: {texte, pastille}, source, fin,
//     modelesActifs}` ; `mention` vaut « local », « personnalisé », « fichier » ou `null` ;
//     `pastille` vaut `success`, `mute`, `error` ou `warning` ; `source` « trousseau »,
//     « environnement » ou `""` ; `fin` « … » suivi des quatre caractères, ou `""` ;
//   - `etatCarte(carte, enCours)` : l'état d'une carte selon le tableau de la spec ;
//   - `tuilesAjout(tuiles, configures, recherche)` : les tuiles de l'étape 1, sans les
//     fournisseurs déjà configurés, filtrées par la recherche (casse et accents ignorés), la tuile
//     « Compatible OpenAI » en dernier ;
//   - `identifiantDepuisNom(nom)` : minuscules, chiffres, tirets ;
//   - `testerAjout(saisie, essayer)` : appelle la route d'essai et rend `{annonce: {role, texte}}`
//     (`status` pour un succès, `alert` pour une erreur) ;
//   - `enregistrerAjout(saisie, {ajouter, enregistrerCle, tester, catalogue})` : ajoute, pose la
//     clé, puis rend `{ferme, carte, section, champ, erreur}` ;
//   - `fermerAjout(saisie)` : la saisie après fermeture de la boîte, clé vidée.
// - `lib/fournisseurs.ts` : `essayerFournisseur(corps)`, `POST` vers
//   `${AGENT_URL}/constat/fournisseurs/essai` (corps JSON) ; rend `{modeles}` ou
//   `{erreur, message}` ; un refus (403, 422) lève une `ErreurProjet` au message du champ `erreur`.
// - `lib/projets.ts` gagne `listerFournisseurs()`, `ajouterFournisseur(id, nom, adresse,
//   cleRequise)`, `modifierAdresse(id, adresse)`, `retirerFournisseur(id)`.
// - `saisieCle.ts` gagne `clesServices(cles)` : les clés de la rubrique Services.
// - Carte reçue du graphe : `{id, nom, sorte, adresse, locale, cle_requise, cle: {presente,
//   source, fin}, test: {etat, classe, teste_le, message} | null, modeles_actifs, connecte}`, où
//   `sorte` vaut `natif`, `prereglage`, `personnalise` ou `fichier`.

type Sorte = "natif" | "prereglage" | "personnalise" | "fichier";
type Source = "trousseau" | "environnement" | null;

interface Carte {
  id: string;
  nom: string;
  sorte: Sorte;
  adresse: string | null;
  locale: boolean;
  cle_requise: boolean;
  cle: { presente: boolean; source: Source; fin: string | null };
  test: { etat: string; classe: string | null; teste_le: string | null; message: string } | null;
  modeles_actifs: number;
  connecte: boolean;
}

interface EtatAffiche {
  texte: string;
  pastille: "success" | "mute" | "error" | "warning";
}

interface CarteAffichee {
  id: string;
  nom: string;
  mention: string | null;
  etat: EtatAffiche;
  source: string;
  fin: string;
  modelesActifs: string;
}

interface Tuile {
  id: string;
  nom: string;
  ligne: string;
}

interface Saisie {
  sorte: Sorte | "compatible";
  fournisseur?: string;
  nom?: string;
  id?: string;
  adresse?: string;
  cle: string;
}

interface Annonce {
  role: "status" | "alert";
  texte: string;
}

type ReponseEssai = { modeles: number } | { erreur: string; message: string };

interface DependancesAjout {
  ajouter: (id: string, nom: string, adresse: string, cleRequise: boolean) => Promise<unknown>;
  enregistrerCle: (nom: string, valeur: string) => Promise<unknown>;
  tester: (id: string) => Promise<unknown>;
  catalogue: (id: string, actualiser: boolean) => Promise<unknown>;
}

interface ResultatAjout {
  ferme: boolean;
  carte: string | null;
  section: string | null;
  champ: string;
  erreur: string | null;
}

interface ModuleFournisseurs {
  rubriqueFournisseurs: (cartes: Carte[]) => {
    cartes: CarteAffichee[];
    encadre: string | null;
    bouton: string;
  };
  etatCarte: (carte: Carte, enCours: boolean) => EtatAffiche;
  tuilesAjout: (
    tuiles: { id: string; nom: string; locale: boolean; cle_requise: boolean }[],
    configures: readonly string[],
    recherche: string,
  ) => Tuile[];
  identifiantDepuisNom: (nom: string) => string;
  testerAjout: (
    saisie: Saisie,
    essayer: (corps: Record<string, unknown>) => Promise<ReponseEssai>,
  ) => Promise<{ annonce: Annonce }>;
  enregistrerAjout: (saisie: Saisie, dependances: DependancesAjout) => Promise<ResultatAjout>;
  fermerAjout: (saisie: Saisie) => Saisie;
}

const CHEMIN_FOURNISSEURS = "./fournisseurs";
const CHEMIN_TRANSPORT = "../../lib/fournisseurs";
const CHEMIN_SAISIE = "./saisieCle";

async function charger(): Promise<ModuleFournisseurs> {
  const module = (await import(
    /* @vite-ignore */ CHEMIN_FOURNISSEURS
  )) as Partial<ModuleFournisseurs>;
  for (const nom of [
    "rubriqueFournisseurs",
    "etatCarte",
    "tuilesAjout",
    "identifiantDepuisNom",
    "testerAjout",
    "enregistrerAjout",
    "fermerAjout",
  ] as const) {
    expect(typeof module[nom], nom).toBe("function");
  }
  return module as ModuleFournisseurs;
}

const VALEUR = "sk-prx-QzxKmwJhpTrbVfy4f2a";

const carte = (id: string, sorte: Sorte, surcharges: Partial<Carte> = {}): Carte => ({
  id,
  nom: id,
  sorte,
  adresse: null,
  locale: false,
  cle_requise: true,
  cle: { presente: true, source: "trousseau", fin: "4f2a" },
  test: null,
  modeles_actifs: 0,
  connecte: true,
  ...surcharges,
});

const ANTHROPIC = carte("anthropic", "natif", {
  nom: "Anthropic",
  modeles_actifs: 2,
  test: { etat: "prete", classe: null, teste_le: "2026-12-14T10:00:00Z", message: "" },
});
const GEMINI = carte("gemini", "prereglage", {
  nom: "Google Gemini",
  cle: { presente: true, source: "environnement", fin: "9b7c" },
  modeles_actifs: 1,
});
const OLLAMA = carte("ollama", "prereglage", {
  nom: "Ollama",
  locale: true,
  cle_requise: false,
  cle: { presente: false, source: null, fin: null },
  adresse: "http://localhost:11434/v1",
});
const PROXY = carte("mon-proxy", "personnalise", {
  nom: "Mon Proxy",
  adresse: "https://proxy.exemple.test/v1",
  cle: { presente: false, source: null, fin: null },
  connecte: false,
});
const FICHIER = carte("local-fichier", "fichier", {
  nom: "local-fichier",
  locale: true,
  cle_requise: false,
  cle: { presente: false, source: null, fin: null },
});

afterEach(() => {
  vi.unstubAllGlobals();
  projets.definirClient(undefined);
});

describe("rubrique Fournisseurs : cartes (spec 72)", () => {
  // Bug attrapé : une carte sans source ni fin de clé (l'utilisateur ne sait pas quelle clé sert) ;
  // le compte des modèles actifs absent ; les cartes dans l'ordre d'arrivée au lieu de natifs,
  // préréglages, personnalisés, fichier.
  it("liste une carte par fournisseur configuré, avec état, source, fin et modèles actifs", async () => {
    const { rubriqueFournisseurs } = await charger();

    const rubrique = rubriqueFournisseurs([FICHIER, PROXY, OLLAMA, ANTHROPIC, GEMINI]);

    expect(rubrique.encadre).toBeNull();
    expect(rubrique.bouton).toBe("Ajouter un fournisseur");
    expect(rubrique.cartes.map((c) => c.id)).toEqual([
      "anthropic",
      "ollama",
      "gemini",
      "mon-proxy",
      "local-fichier",
    ]);
    const [anthropic, ollama, gemini, proxy, fichier] = rubrique.cartes;
    expect(anthropic).toMatchObject({
      nom: "Anthropic",
      mention: null,
      etat: { texte: "Prête", pastille: "success" },
      source: "trousseau",
      fin: "…4f2a",
      modelesActifs: "2 modèles actifs",
    });
    expect(gemini).toMatchObject({ source: "environnement", fin: "…9b7c" });
    expect(gemini?.modelesActifs).toBe("1 modèle actif");
    expect(ollama?.mention).toBe("local");
    expect(ollama).toMatchObject({ source: "", fin: "" });
    expect(proxy?.mention).toBe("personnalisé");
    expect(fichier?.mention).toBe("fichier");
  });

  // Bug attrapé : une rubrique vide affichée sans rien (l'utilisateur ne sait pas que l'agent ne
  // peut pas répondre), ou sans bouton d'ajout.
  it("sans fournisseur, affiche l'encadré vide et le bouton d'ajout", async () => {
    const { rubriqueFournisseurs } = await charger();

    const rubrique = rubriqueFournisseurs([]);

    expect(rubrique.cartes).toEqual([]);
    expect(rubrique.encadre).toBe(
      "Aucun fournisseur branché. Sans fournisseur, l'agent ne peut pas répondre.",
    );
    expect(rubrique.bouton).toBe("Ajouter un fournisseur");
  });

  // Bug attrapé : une clé refusée affichée « Prête » (dernier test ignoré) ; une panne de réseau
  // et un quota confondus avec un refus ; un personnalisé sans clé dit « Non testée » au lieu de
  // « Clé absente » ; aucun état pendant le test.
  it("donne à chaque carte l'état du tableau de la spec, texte et pastille", async () => {
    const { etatCarte } = await charger();
    const teste = (etat: string, classe: string | null = null) => ({
      etat,
      classe,
      teste_le: "2026-12-14T10:00:00Z",
      message: "",
    });

    expect(etatCarte(ANTHROPIC, false)).toEqual({ texte: "Prête", pastille: "success" });
    expect(etatCarte(GEMINI, false)).toEqual({ texte: "Non testée", pastille: "mute" });
    expect(etatCarte(GEMINI, true)).toEqual({ texte: "Test en cours…", pastille: "mute" });
    expect(etatCarte({ ...GEMINI, test: teste("refusee", "cle_refusee") }, false)).toEqual({
      texte: "Clé refusée par le fournisseur",
      pastille: "error",
    });
    expect(etatCarte({ ...GEMINI, test: teste("erreur", "quota") }, false)).toEqual({
      texte: "Quota ou crédit épuisé",
      pastille: "warning",
    });
    const injoignable = etatCarte({ ...GEMINI, test: teste("erreur", "reseau") }, false);
    expect(injoignable.pastille).toBe("warning");
    expect(injoignable.texte).toContain("Le serveur ne répond pas");
    const local = etatCarte({ ...OLLAMA, test: teste("erreur", "reseau") }, false);
    expect(local.texte).toContain("vérifie qu'il tourne");
    expect(etatCarte(PROXY, false)).toEqual({ texte: "Clé absente", pastille: "mute" });
  });
});

describe("boîte d'ajout : tuiles (spec 72)", () => {
  const TUILES = [
    { id: "openai", nom: "OpenAI", locale: false, cle_requise: true },
    { id: "gemini", nom: "Google Gemini", locale: false, cle_requise: true },
    { id: "mistral", nom: "Mistral", locale: false, cle_requise: true },
    { id: "ollama", nom: "Ollama", locale: true, cle_requise: false },
    { id: "lm-studio", nom: "LM Studio", locale: true, cle_requise: false },
  ];

  // Bug attrapé : OpenAI proposé alors qu'il a déjà une carte (doublon refusé à l'enregistrement) ;
  // la tuile « Compatible OpenAI » absente ou noyée au milieu ; la ligne d'un local dit « Clé API ».
  it("ne propose pas un fournisseur déjà configuré et finit par « Compatible OpenAI »", async () => {
    const { tuilesAjout } = await charger();

    const tuiles = tuilesAjout(TUILES, ["openai", "ollama"], "");

    expect(tuiles.map((t) => t.nom)).toEqual([
      "Google Gemini",
      "Mistral",
      "LM Studio",
      "Compatible OpenAI",
    ]);
    expect(tuiles[0]?.ligne).toBe("Clé API");
    expect(tuiles[2]?.ligne).toBe("Local, sans clé");
    expect(tuiles.at(-1)?.ligne).toBe("Adresse et clé de ton choix");
  });

  // Bug attrapé : la recherche sensible à la casse ou aux accents, ou qui ne filtre rien.
  it("la recherche filtre les tuiles sans tenir compte de la casse", async () => {
    const { tuilesAjout } = await charger();

    expect(tuilesAjout(TUILES, [], "GEMINI").map((t) => t.id)).toEqual(["gemini"]);
    expect(tuilesAjout(TUILES, [], "studio").map((t) => t.id)).toEqual(["lm-studio"]);
    expect(tuilesAjout(TUILES, ["gemini"], "gemini")).toEqual([]);
  });
});

describe("boîte d'ajout : identifiant d'un personnalisé (spec 72)", () => {
  // Bug attrapé : l'identifiant garde espaces, majuscules ou accents (refusé par le serveur), ou
  // garde des tirets en tête et en fin.
  it.each([
    ["Mon Proxy", "mon-proxy"],
    ["  Serveur  d'équipe 02 ", "serveur-d-equipe-02"],
    ["vLLM / Labo", "vllm-labo"],
  ])("déduit « %s » → %s", async (nom, attendu) => {
    const { identifiantDepuisNom } = await charger();

    expect(identifiantDepuisNom(nom)).toBe(attendu);
  });
});

describe("boîte d'ajout : tester avant d'enregistrer (spec 72)", () => {
  // Bug attrapé : la valeur saisie n'est pas envoyée (l'essai éprouve la clé de l'environnement) ;
  // un personnalisé essayé par son identifiant au lieu de son adresse ; le succès annoncé sans le
  // nombre de modèles.
  it("envoie la valeur à la route d'essai et affiche le nombre de modèles", async () => {
    const { testerAjout } = await charger();
    const essayer = vi.fn<(corps: Record<string, unknown>) => Promise<ReponseEssai>>(async () => ({
      modeles: 31,
    }));

    const prereglage = await testerAjout(
      { sorte: "prereglage", fournisseur: "gemini", cle: VALEUR },
      essayer,
    );
    const perso = await testerAjout(
      {
        sorte: "personnalise",
        nom: "Mon Proxy",
        id: "mon-proxy",
        adresse: "https://proxy.exemple.test/v1",
        cle: VALEUR,
      },
      essayer,
    );

    expect(essayer.mock.calls[0]?.[0]).toEqual({ fournisseur: "gemini", valeur: VALEUR });
    expect(essayer.mock.calls[1]?.[0]).toEqual({
      adresse: "https://proxy.exemple.test/v1",
      valeur: VALEUR,
    });
    expect(prereglage.annonce).toEqual({ role: "status", texte: "Connexion réussie : 31 modèles" });
    expect(perso.annonce.role).toBe("status");
  });

  // Bug attrapé : une erreur classée affichée comme un succès, ou hors d'une `role="alert"` (le
  // lecteur d'écran ne l'annonce pas) ; un refus de la route avalé.
  it("affiche l'erreur classée ou le refus de la route en role=alert", async () => {
    const { testerAjout } = await charger();
    const saisie: Saisie = { sorte: "prereglage", fournisseur: "gemini", cle: VALEUR };

    const classee = await testerAjout(saisie, async () => ({
      erreur: "cle_refusee",
      message: "Clé refusée par le fournisseur.",
    }));
    const refusee = await testerAjout(saisie, async () => {
      throw new projets.ErreurProjet("Adresse refusée : identifiants interdits.");
    });

    expect(classee.annonce).toEqual({ role: "alert", texte: "Clé refusée par le fournisseur." });
    expect(refusee.annonce).toEqual({
      role: "alert",
      texte: "Adresse refusée : identifiants interdits.",
    });
  });

  // Bug attrapé : la clé reste dans le champ après la fermeture de la boîte (elle réapparaît à la
  // réouverture, ou reste dans la mémoire du composant).
  it("vide le champ de la clé à la fermeture", async () => {
    const { fermerAjout } = await charger();

    const ferme = fermerAjout({ sorte: "prereglage", fournisseur: "gemini", cle: VALEUR });

    expect(ferme.cle).toBe("");
  });
});

describe("boîte d'ajout : enregistrer (spec 72)", () => {
  const SAISIE: Saisie = {
    sorte: "personnalise",
    nom: "Mon Proxy",
    id: "mon-proxy",
    adresse: "https://proxy.exemple.test/v1",
    cle: VALEUR,
  };

  // Bug attrapé : la clé posée avant l'ajout (refusée en 404 : le nom n'est pas encore dans la
  // liste blanche) ; la clé envoyée au graphe ; la boîte qui reste ouverte ; la carte ouverte sur
  // « Connexion » au lieu de « Modèles ».
  it("appelle ajouter_fournisseur puis la route des clés, ferme la boîte et ouvre la carte sur Modèles", async () => {
    const { enregistrerAjout } = await charger();
    const ordre: string[] = [];
    const dependances: DependancesAjout = {
      ajouter: vi.fn(async (id: string) => {
        ordre.push(`ajouter:${id}`);
        return { ...PROXY, variable_cle: "CONSTAT_CLE_MON_PROXY" };
      }),
      enregistrerCle: vi.fn(async (nom: string) => {
        ordre.push(`cle:${nom}`);
        return { presente: true, source: "trousseau", fin: "4f2a" };
      }),
      tester: vi.fn(async () => ({ etat: "prete" })),
      catalogue: vi.fn(async () => ({ modeles: [] })),
    };

    const resultat = await enregistrerAjout(SAISIE, dependances);

    expect(dependances.ajouter).toHaveBeenCalledWith(
      "mon-proxy",
      "Mon Proxy",
      "https://proxy.exemple.test/v1",
      true,
    );
    expect(JSON.stringify(vi.mocked(dependances.ajouter).mock.calls)).not.toContain(VALEUR);
    expect(dependances.enregistrerCle).toHaveBeenCalledWith("CONSTAT_CLE_MON_PROXY", VALEUR);
    expect(ordre.slice(0, 2)).toEqual(["ajouter:mon-proxy", "cle:CONSTAT_CLE_MON_PROXY"]);
    expect(resultat).toMatchObject({
      ferme: true,
      carte: "mon-proxy",
      section: "modeles",
      champ: "",
      erreur: null,
    });
  });

  // Bug attrapé : un personnalisé sans clé déclaré « clé requise » (il resterait « Clé absente »
  // pour toujours) ; une clé vide envoyée à la route (refus 422).
  it("enregistre un personnalisé sans clé sans appeler la route des clés", async () => {
    const { enregistrerAjout } = await charger();
    const dependances: DependancesAjout = {
      ajouter: vi.fn(async () => PROXY),
      enregistrerCle: vi.fn(async () => ({})),
      tester: vi.fn(async () => ({})),
      catalogue: vi.fn(async () => ({})),
    };

    const resultat = await enregistrerAjout({ ...SAISIE, cle: "" }, dependances);

    expect(vi.mocked(dependances.ajouter).mock.calls[0]?.[3]).toBe(false);
    expect(dependances.enregistrerCle).not.toHaveBeenCalled();
    expect(resultat.ferme).toBe(true);
  });

  // Bug attrapé : un refus de l'ajout (identifiant pris) ferme quand même la boîte, ou pose la clé
  // d'un fournisseur qui n'existe pas, ou laisse la valeur dans le champ.
  it("après un refus de l'ajout, garde la boîte ouverte, vide le champ et ne pose pas la clé", async () => {
    const { enregistrerAjout } = await charger();
    const dependances: DependancesAjout = {
      ajouter: vi.fn(async () => {
        throw new projets.ErreurProjet("Identifiant déjà pris : mon-proxy.");
      }),
      enregistrerCle: vi.fn(async () => ({})),
      tester: vi.fn(async () => ({})),
      catalogue: vi.fn(async () => ({})),
    };

    const resultat = await enregistrerAjout(SAISIE, dependances);

    expect(resultat).toMatchObject({
      ferme: false,
      champ: "",
      erreur: "Identifiant déjà pris : mon-proxy.",
    });
    expect(dependances.enregistrerCle).not.toHaveBeenCalled();
  });
});

describe("rubrique Services et lien direct « Clés » (spec 72)", () => {
  // Bug attrapé : les clés de modèle restent dans Services (deux endroits pour la même clé).
  it("la rubrique Services ne liste que TypeSafe et LangSmith", async () => {
    const module = (await import(/* @vite-ignore */ CHEMIN_SAISIE)) as Record<string, unknown>;
    expect(typeof module.clesServices).toBe("function");
    const clesServices = module.clesServices as (cles: { nom: string }[]) => { nom: string }[];
    const cles = [
      "OPENROUTER_API_KEY",
      "ANTHROPIC_API_KEY",
      "DEEPSEEK_API_KEY",
      "OPENAI_API_KEY",
      "TYPESAFE_API_KEY",
      "LANGSMITH_API_KEY",
      "CONSTAT_CLE_MON_PROXY",
    ].map((nom) => ({ nom, role: "", presente: false, source: null, fin: null }));

    expect(clesServices(cles).map((c) => c.nom)).toEqual(["TYPESAFE_API_KEY", "LANGSMITH_API_KEY"]);
  });

  // Bug attrapé : l'erreur « clé absente » ouvre Services, où la clé du modèle n'est plus.
  it("le lien direct « Clés » ouvre Fournisseurs, rubrique placée juste après Modèles", () => {
    const table = rubriques.LIENS_DIRECTS as Record<string, string>;
    const ids = rubriques.IDS_RUBRIQUES as readonly string[];

    expect(table.cleAbsente).toBe("fournisseurs");
    expect(ids).toContain("fournisseurs");
    expect(ids[ids.indexOf("modeles") + 1]).toBe("fournisseurs");
  });
});

interface ModuleTransport {
  essayerFournisseur: (corps: Record<string, unknown>) => Promise<ReponseEssai>;
}

async function transport(): Promise<ModuleTransport> {
  const module = (await import(/* @vite-ignore */ CHEMIN_TRANSPORT)) as Partial<ModuleTransport>;
  expect(typeof module.essayerFournisseur).toBe("function");
  return module as ModuleTransport;
}

function reponseJson(statut: number, corps: unknown): Response {
  return new Response(JSON.stringify(corps), {
    status: statut,
    headers: { "Content-Type": "application/json" },
  });
}

describe("transport de l'essai (spec 72, décision 0021)", () => {
  // Bug attrapé : la clé part par un run du graphe (points de reprise, traces) ou dans l'adresse.
  it("envoie la valeur à la route d'essai par un POST au corps JSON", async () => {
    const { essayerFournisseur } = await transport();
    const fetch = vi.fn(async () => reponseJson(200, { modeles: 31 }));
    vi.stubGlobal("fetch", fetch);

    const reponse = await essayerFournisseur({ fournisseur: "gemini", valeur: VALEUR });

    expect(reponse).toEqual({ modeles: 31 });
    const [adresse, options] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(adresse).toBe(`${AGENT_URL}/constat/fournisseurs/essai`);
    expect(adresse).not.toContain(VALEUR);
    expect(options.method).toBe("POST");
    expect(JSON.parse(String(options.body))).toEqual({ fournisseur: "gemini", valeur: VALEUR });
  });

  // Bug attrapé : une erreur classée levée comme un refus (perd sa classe), ou un refus 422 lu
  // comme une erreur classée sans message.
  it("rend l'erreur classée et lève le message d'un refus", async () => {
    const { essayerFournisseur } = await transport();
    const classee = { erreur: "reseau", message: "Le serveur ne répond pas." };
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(reponseJson(200, classee))
        .mockResolvedValueOnce(reponseJson(422, { erreur: "Adresse refusée." })),
    );

    await expect(essayerFournisseur({ adresse: "http://localhost:8080/v1" })).resolves.toEqual(
      classee,
    );
    const refus = essayerFournisseur({ adresse: "ftp://x/v1" });
    await expect(refus).rejects.toBeInstanceOf(projets.ErreurProjet);
  });
});

interface TransportGraphe {
  listerFournisseurs: () => Promise<unknown>;
  ajouterFournisseur: (
    id: string,
    nom: string,
    adresse: string,
    cleRequise: boolean,
  ) => Promise<unknown>;
  modifierAdresse: (id: string, adresse: string) => Promise<unknown>;
  retirerFournisseur: (id: string) => Promise<unknown>;
}

describe("transport des actions du graphe projet (spec 72)", () => {
  // Bug attrapé : un nom d'action ou d'argument qui ne correspond pas au graphe (« Action
  // inconnue ») ; `cle_requise` envoyé en camelCase (ignoré, clé jamais requise).
  it("appelle lister, ajouter, modifier_adresse et retirer avec leurs arguments", async () => {
    const module = projets as unknown as Partial<TransportGraphe>;
    for (const nom of [
      "listerFournisseurs",
      "ajouterFournisseur",
      "modifierAdresse",
      "retirerFournisseur",
    ] as const) {
      expect(typeof module[nom], nom).toBe("function");
    }
    const { listerFournisseurs, ajouterFournisseur, modifierAdresse, retirerFournisseur } =
      module as TransportGraphe;
    const wait = vi.fn().mockResolvedValue({ ok: true, erreur: null, resultat: {} });
    projets.definirClient({ runs: { wait } });

    await listerFournisseurs();
    await ajouterFournisseur("mon-proxy", "Mon Proxy", "https://proxy.exemple.test/v1", true);
    await modifierAdresse("mon-proxy", "http://localhost:8080/v1");
    await retirerFournisseur("mon-proxy");

    const entrees = wait.mock.calls.map((appel) => (appel[2] as { input: unknown }).input);
    expect(entrees).toEqual([
      { action: "lister_fournisseurs" },
      {
        action: "ajouter_fournisseur",
        id: "mon-proxy",
        nom: "Mon Proxy",
        adresse: "https://proxy.exemple.test/v1",
        cle_requise: true,
      },
      { action: "modifier_adresse", id: "mon-proxy", adresse: "http://localhost:8080/v1" },
      { action: "retirer_fournisseur", id: "mon-proxy" },
    ]);
  });
});

describe("la valeur saisie n'est gardée nulle part (spec 72)", () => {
  // Bug attrapé : la clé saisie dans la boîte d'ajout rejoint l'état d'interface ou un brouillon
  // et reste en clair dans le `localStorage`.
  it("n'écrit jamais la valeur dans le localStorage, au test, à l'enregistrement ou à l'échec", async () => {
    const { testerAjout, enregistrerAjout } = await charger();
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
    const saisie: Saisie = {
      sorte: "personnalise",
      nom: "Mon Proxy",
      id: "mon-proxy",
      adresse: "https://proxy.exemple.test/v1",
      cle: VALEUR,
    };
    const deps = (echoue: boolean): DependancesAjout => ({
      ajouter: async () => {
        if (echoue) throw new projets.ErreurProjet("Refus.");
        return { ...PROXY, variable_cle: "CONSTAT_CLE_MON_PROXY" };
      },
      enregistrerCle: async () => ({ presente: true, source: "trousseau", fin: "4f2a" }),
      tester: async () => ({}),
      catalogue: async () => ({}),
    });

    await testerAjout(saisie, async () => ({ modeles: 3 }));
    await enregistrerAjout(saisie, deps(false));
    await enregistrerAjout(saisie, deps(true));

    for (const valeur of contenu.values()) expect(valeur).not.toContain(VALEUR.slice(-8));
  });

  // Bug attrapé : le champ de la clé passe par l'état d'interface ou les brouillons, s'affiche en
  // clair ou se laisse remplir par le navigateur. Sans DOM, le test lit le code des composants
  // dont le nom contient « Fournisseur » (rubrique, carte, boîte d'ajout).
  it("les composants des fournisseurs n'importent ni l'état d'interface ni les brouillons, et masquent le champ", () => {
    const dossier = new URL("./", import.meta.url);
    const fichiers = readdirSync(dossier).filter((f) => /Fournisseur.*\.tsx$/.test(f));
    const code = fichiers
      .map((f) => readFileSync(new URL(f, dossier), "utf8"))
      .join("\n")
      .replace(/\/\*[\s\S]*?\*\/|\/\/.*$/gm, "");

    expect(fichiers).toContain("RubriqueFournisseurs.tsx");
    expect(code).not.toMatch(/from\s+["'][^"']*etatInterface["']/);
    expect(code).not.toMatch(/\b(localStorage|sessionStorage)\b|ecrireBrouillon|modifierEtatLocal/);
    expect(code).toContain('type="password"');
    expect(code).toMatch(/autoComplete="(off|new-password)"/);
  });
});
