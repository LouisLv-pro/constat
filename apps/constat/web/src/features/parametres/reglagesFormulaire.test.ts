import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";
import { creerGardeBrouillons } from "./gardeBrouillons";

// Spec 62 : la rubrique Général devient un formulaire (réglages du harnais modifiables). Sans DOM
// de test, la rubrique est éprouvée par un module pur, chargé à l'exécution : tant qu'il manque,
// chaque test échoue, pas la compilation.
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - un réglage lu par l'action `reglages` porte `nom`, `libelle`, `valeur`, `defaut`, `source`
//   (`environnement`, `utilisateur`, `defaut`), `type` (`liste`, `entier`, `nombre`, `texte`),
//   `min` et `max` (bornes d'un nombre, longueur d'un texte, `null` pour une liste) et `choix`
//   (valeurs permises d'une liste, `null` sinon) ; `choix` de la réflexion : `""` (« Auto ») puis
//   `low` à `max` ;
// - `features/parametres/reglagesFormulaire.ts`, module pur :
//   - `champReglage(reglage)` : `{nom, libelle, champ, options, verrouille, mention, retablir}`.
//     `champ` vaut `liste`, `nombre` (entier ou nombre) ou `texte` ; `options` : `{valeur,
//     libelle}` d'une liste (`[]` sinon) ; `verrouille` et `mention` (« fixé par l'environnement
//     (CONSTAT_<NOM>) », `null` sinon) pour une source `environnement` ; `retablir` : le bouton
//     « Rétablir le défaut » est affiché ;
//   - `erreursSaisie(reglages, saisie)` : `saisie` porte la valeur brute (texte du champ) des
//     seuls champs touchés ; rend `{NOM: message}` des champs refusés (affiché sous le champ) ;
//   - `peutEnregistrer(reglages, saisie)` : faux tant qu'un champ est refusé ;
//   - `saisieModifiee(reglages, saisie)` : vrai si une valeur saisie diffère de la valeur en
//     usage (drapeau `modifie` de la garde des brouillons, rubrique `general`) ;
//   - `enregistrerReglages(reglages, saisie, definir)` : sans refus, appelle une fois
//     `definir(valeurs)` avec les seules valeurs changées, typées (un nombre pour un entier ou un
//     nombre), et rend `{statut: "Enregistré", erreurs: {}, erreur: null}` (`statut` affiché en
//     `role="status"`) ; avec un refus, n'appelle pas `definir` et rend `{statut: null, erreurs,
//     erreur: null}` ; si `definir` rejette, rend `{statut: null, erreurs: {}, erreur: <message>}`.
// - `lib/projets.ts` gagne `definirReglages(valeurs)` et `retablirReglage(nom)`, qui appellent
//   les actions `definir_reglages` (`valeurs`) et `retablir_reglage` (`nom`) du graphe `projet`.

type Source = "environnement" | "utilisateur" | "defaut";
type TypeReglage = "liste" | "entier" | "nombre" | "texte";

interface ReglageModifiable {
  nom: string;
  libelle: string;
  valeur: string | number;
  defaut: string | number;
  source: Source;
  type: TypeReglage;
  min: number | null;
  max: number | null;
  choix: string[] | null;
}

interface OptionChamp {
  valeur: string;
  libelle: string;
}

interface ChampReglage {
  nom: string;
  libelle: string;
  champ: "liste" | "nombre" | "texte";
  options: OptionChamp[];
  verrouille: boolean;
  mention: string | null;
  retablir: boolean;
}

type Saisie = Record<string, string>;
type Valeurs = Record<string, string | number>;
type Definir = (valeurs: Valeurs) => Promise<unknown>;

interface Enregistrement {
  statut: string | null;
  erreurs: Record<string, string>;
  erreur: string | null;
}

interface ModuleFormulaire {
  champReglage: (reglage: ReglageModifiable) => ChampReglage;
  erreursSaisie: (reglages: ReglageModifiable[], saisie: Saisie) => Record<string, string>;
  peutEnregistrer: (reglages: ReglageModifiable[], saisie: Saisie) => boolean;
  saisieModifiee: (reglages: ReglageModifiable[], saisie: Saisie) => boolean;
  enregistrerReglages: (
    reglages: ReglageModifiable[],
    saisie: Saisie,
    definir: Definir,
  ) => Promise<Enregistrement>;
}

const CHEMIN_FORMULAIRE = "./reglagesFormulaire";

async function charger(): Promise<ModuleFormulaire> {
  const module = (await import(/* @vite-ignore */ CHEMIN_FORMULAIRE)) as Partial<ModuleFormulaire>;
  expect(typeof module.champReglage).toBe("function");
  expect(typeof module.erreursSaisie).toBe("function");
  expect(typeof module.peutEnregistrer).toBe("function");
  expect(typeof module.saisieModifiee).toBe("function");
  expect(typeof module.enregistrerReglages).toBe("function");
  return module as ModuleFormulaire;
}

const SONNET = "openrouter:anthropic/claude-sonnet-5.5";
const OPUS = "anthropic:claude-opus-5-5";
const DEEPSEEK = "deepseek:deepseek-chat";

function reglage(
  nom: string,
  type: TypeReglage,
  valeur: string | number,
  surcharges: Partial<ReglageModifiable> = {},
): ReglageModifiable {
  return {
    nom,
    libelle: `Libellé ${nom}`,
    valeur,
    defaut: valeur,
    source: "defaut",
    type,
    min: null,
    max: null,
    choix: null,
    ...surcharges,
  };
}

const MODELE = reglage("MODEL", "liste", SONNET, { choix: [SONNET, OPUS, DEEPSEEK] });
const REFLEXION = reglage("NIVEAU_RAISONNEMENT", "liste", "", {
  choix: ["", "low", "medium", "high", "xhigh", "max"],
});
const DECISION = reglage("MODELE_DECISION", "texte", "jev-1.13.0", { min: 1, max: 100 });
const TOKENS = reglage("BUDGET_TOKENS_PAR_FIL", "entier", 300_000, {
  min: 10_000,
  max: 10_000_000,
});
const COUT = reglage("BUDGET_COUT_PAR_FIL", "nombre", 2, { min: 0.1, max: 1000 });
const APPELS = reglage("MAX_APPELS_MODELE_PAR_TOUR", "entier", 12, { min: 1, max: 50 });
const SEUIL = reglage("SEUIL_HORS_SUJET", "nombre", 0.15, { min: 0, max: 1 });

const REGLAGES: ReglageModifiable[] = [MODELE, REFLEXION, DECISION, TOKENS, COUT, APPELS, SEUIL];

/** La borne figure dans le message, écrite `10 000`, `10000`, `0,1` ou `0.1`, et pas comme
 * morceau d'un autre nombre (`50` n'est pas dans `501`). */
function porteLaBorne(message: string | undefined, borne: string): boolean {
  if (!message) return false;
  const propre = message.replace(/(?<=\d)\s(?=\d{3}(?!\d))/gu, "").replace(/(?<=\d),(?=\d)/g, ".");
  const motif = borne.replace(".", "\\.");
  return new RegExp(`(?<![\\d.])${motif}(?!\\d|\\.\\d)`).test(propre);
}

describe("rubrique Général : champs (spec 62)", () => {
  // Bug attrapé : `MODEL` en champ texte libre (un `id` inventé tapé à la main) ou sans les
  // modèles actifs ; la réflexion sans « Auto », avec les valeurs brutes (`xhigh`) pour
  // libellés, ou dans le désordre ; un budget en champ texte.
  it("donne à chaque réglage le champ de son type, MODEL avec les modèles actifs", async () => {
    const { champReglage } = await charger();

    const modele = champReglage(MODELE);
    expect(modele.champ).toBe("liste");
    expect(modele.options.map((o) => o.valeur)).toEqual([SONNET, OPUS, DEEPSEEK]);
    expect(modele.libelle).toBe(MODELE.libelle);

    expect(champReglage(REFLEXION)).toMatchObject({
      champ: "liste",
      options: [
        { valeur: "", libelle: "Auto" },
        { valeur: "low", libelle: "Légère" },
        { valeur: "medium", libelle: "Moyenne" },
        { valeur: "high", libelle: "Poussée" },
        { valeur: "xhigh", libelle: "Très poussée" },
        { valeur: "max", libelle: "Maximale" },
      ],
    });
    for (const nombre of [TOKENS, COUT, APPELS, SEUIL]) {
      expect(champReglage(nombre)).toMatchObject({ champ: "nombre", options: [] });
    }
    expect(champReglage(DECISION)).toMatchObject({ champ: "texte", options: [] });
  });
});

describe("rubrique Général : réglage fixé par l'environnement (spec 62)", () => {
  // Bug attrapé : un réglage fixé par `CONSTAT_<NOM>` reste modifiable (le serveur refuse, ou
  // pire, la valeur saisie part quand même) ; la mention ne nomme pas la variable ; un réglage
  // libre affiché verrouillé.
  it("verrouille le champ avec sa mention et n'envoie jamais sa valeur", async () => {
    const { champReglage, enregistrerReglages } = await charger();
    const fixe = { ...MODELE, valeur: DEEPSEEK, source: "environnement" as const };

    const champ = champReglage(fixe);

    expect(champ.verrouille).toBe(true);
    expect(champ.mention).toMatch(/fixé par l['’]environnement \(`?CONSTAT_MODEL`?\)/i);
    expect(champ.retablir).toBe(false);
    const libre = champReglage(APPELS);
    expect(libre.verrouille).toBe(false);
    expect(libre.mention).toBeNull();

    const definir = vi.fn<Definir>(async () => ({}));
    await enregistrerReglages(
      [fixe, APPELS],
      { MODEL: SONNET, MAX_APPELS_MODELE_PAR_TOUR: "3" },
      definir,
    );
    expect(definir).toHaveBeenCalledTimes(1);
    expect(definir.mock.calls[0]?.[0]).toEqual({ MAX_APPELS_MODELE_PAR_TOUR: 3 });
  });
});

describe("rubrique Général : valeur hors bornes (spec 62)", () => {
  // Bug attrapé : une borne non contrôlée côté interface (le refus n'arrive qu'après l'envoi,
  // sans être rattaché au champ) ; un message sans la borne ; une borne exclue (`50` refusé) ;
  // « Enregistrer » qui part quand même avec un champ refusé.
  it("refuse sous le champ avec la borne et bloque Enregistrer", async () => {
    const { erreursSaisie, peutEnregistrer, enregistrerReglages } = await charger();

    const erreurs = erreursSaisie(REGLAGES, {
      MAX_APPELS_MODELE_PAR_TOUR: "51",
      BUDGET_TOKENS_PAR_FIL: "9999",
      BUDGET_COUT_PAR_FIL: "0.05",
      MODELE_DECISION: "j".repeat(101),
      SEUIL_HORS_SUJET: "1",
    });

    expect(porteLaBorne(erreurs.MAX_APPELS_MODELE_PAR_TOUR, "50")).toBe(true);
    expect(porteLaBorne(erreurs.BUDGET_TOKENS_PAR_FIL, "10000")).toBe(true);
    expect(porteLaBorne(erreurs.BUDGET_COUT_PAR_FIL, "0.1")).toBe(true);
    expect(porteLaBorne(erreurs.MODELE_DECISION, "100")).toBe(true);
    expect(Object.keys(erreurs).sort()).toEqual([
      "BUDGET_COUT_PAR_FIL",
      "BUDGET_TOKENS_PAR_FIL",
      "MAX_APPELS_MODELE_PAR_TOUR",
      "MODELE_DECISION",
    ]);
    const zero = erreursSaisie(REGLAGES, { MAX_APPELS_MODELE_PAR_TOUR: "0" });
    expect(porteLaBorne(zero.MAX_APPELS_MODELE_PAR_TOUR, "1")).toBe(true);
    for (const [nom, brut] of [
      ["MAX_APPELS_MODELE_PAR_TOUR", "1.5"],
      ["MAX_APPELS_MODELE_PAR_TOUR", "douze"],
      ["MAX_APPELS_MODELE_PAR_TOUR", ""],
      ["MODELE_DECISION", ""],
      ["MODELE_DECISION", "jev 1.14.0"],
      ["MODEL", "openrouter:inconnu/modele-qzx"],
      ["NIVEAU_RAISONNEMENT", "minimal"],
    ] as const) {
      expect(erreursSaisie(REGLAGES, { [nom]: brut })[nom], `${nom}=${brut}`).toBeTruthy();
    }
    const bornes = { MAX_APPELS_MODELE_PAR_TOUR: "50", SEUIL_HORS_SUJET: "0" };
    expect(erreursSaisie(REGLAGES, bornes)).toEqual({});

    const saisie = { MAX_APPELS_MODELE_PAR_TOUR: "51", BUDGET_COUT_PAR_FIL: "5" };
    expect(peutEnregistrer(REGLAGES, saisie)).toBe(false);
    const definir = vi.fn<Definir>(async () => ({}));
    const resultat = await enregistrerReglages(REGLAGES, saisie, definir);
    expect(definir).not.toHaveBeenCalled();
    expect(resultat.statut).toBeNull();
    expect(porteLaBorne(resultat.erreurs.MAX_APPELS_MODELE_PAR_TOUR, "50")).toBe(true);
    expect(peutEnregistrer(REGLAGES, { MAX_APPELS_MODELE_PAR_TOUR: "50" })).toBe(true);
  });
});

describe("rubrique Général : Enregistrer (spec 62)", () => {
  // Bug attrapé : tout le formulaire envoyé (un réglage inchangé passe en source
  // « utilisateur » et ne suit plus son défaut) ; un entier envoyé en texte (`"3"`, refusé par le
  // serveur) ; « 0.150 » pris pour un changement de 0,15 ; aucune confirmation après l'envoi ;
  // un refus du serveur annoncé « Enregistré ».
  it("envoie seulement les valeurs changées, typées, puis annonce Enregistré", async () => {
    const { enregistrerReglages } = await charger();
    const definir = vi.fn<Definir>(async () => ({}));

    const resultat = await enregistrerReglages(
      REGLAGES,
      {
        MODEL: OPUS,
        NIVEAU_RAISONNEMENT: "medium",
        BUDGET_COUT_PAR_FIL: "5",
        MAX_APPELS_MODELE_PAR_TOUR: "12",
        SEUIL_HORS_SUJET: "0.150",
        BUDGET_TOKENS_PAR_FIL: "300000",
        MODELE_DECISION: "jev-1.13.0",
      },
      definir,
    );

    expect(definir).toHaveBeenCalledTimes(1);
    expect(definir.mock.calls[0]?.[0]).toEqual({
      MODEL: OPUS,
      NIVEAU_RAISONNEMENT: "medium",
      BUDGET_COUT_PAR_FIL: 5,
    });
    expect(resultat).toEqual({ statut: "Enregistré", erreurs: {}, erreur: null });

    const entier = vi.fn<Definir>(async () => ({}));
    await enregistrerReglages(REGLAGES, { MAX_APPELS_MODELE_PAR_TOUR: "3" }, entier);
    expect(entier.mock.calls[0]?.[0]).toEqual({ MAX_APPELS_MODELE_PAR_TOUR: 3 });
    expect(typeof entier.mock.calls[0]?.[0]?.MAX_APPELS_MODELE_PAR_TOUR).toBe("number");

    const refus = vi.fn<Definir>(async () => {
      throw new projets.ErreurProjet("Modèle refusé.");
    });
    const refuse = await enregistrerReglages(REGLAGES, { MODEL: DEEPSEEK }, refus);
    expect(refuse.statut).toBeNull();
    expect(refuse.erreur).toContain("Modèle refusé.");
  });
});

describe("rubrique Général : Rétablir le défaut (spec 62)", () => {
  // Bug attrapé : « Rétablir le défaut » proposé pour un réglage déjà à son défaut (le bouton ne
  // fait rien) ou fixé par l'environnement (le serveur le refuse), ou absent d'une valeur de
  // l'utilisateur.
  it("n'apparaît que pour une valeur de l'utilisateur", async () => {
    const { champReglage } = await charger();

    expect(champReglage({ ...APPELS, valeur: 3, source: "utilisateur" }).retablir).toBe(true);
    expect(champReglage({ ...APPELS, source: "defaut" }).retablir).toBe(false);
    expect(champReglage({ ...APPELS, valeur: 3, source: "environnement" }).retablir).toBe(false);
  });
});

describe("rubrique Général : garde des brouillons (spec 62, spec 48)", () => {
  // Bug attrapé : la rubrique Général ne déclare pas sa saisie à la garde (changer de rubrique
  // perd la saisie sans prévenir) ; une saisie identique à la valeur en usage (« 12 » tapé sur
  // 12) ouvre la boîte pour rien.
  it("ouvre la boîte de garde en quittant la rubrique avec une saisie non enregistrée", async () => {
    const { saisieModifiee } = await charger();

    expect(saisieModifiee(REGLAGES, {})).toBe(false);
    const identique = { MAX_APPELS_MODELE_PAR_TOUR: "12", MODEL: SONNET };
    expect(saisieModifiee(REGLAGES, identique)).toBe(false);
    const saisie = { MAX_APPELS_MODELE_PAR_TOUR: "3" };
    expect(saisieModifiee(REGLAGES, saisie)).toBe(true);

    const garde = creerGardeBrouillons();
    garde.declarerBrouillon("general", {
      modifie: saisieModifiee(REGLAGES, saisie),
      enregistrer: async () => true,
    });
    const executer = vi.fn();

    const vers = { type: "rubrique", cible: "modeles" } as const;
    const sortie = garde.demanderSortie("general", vers, executer);

    expect(sortie).toBe(false);
    expect(executer).not.toHaveBeenCalled();
    expect(garde.aPointDansLeRail("general")).toBe(true);
    expect(garde.boiteOuverte()).toEqual({
      rubrique: "general",
      action: { type: "rubrique", cible: "modeles" },
    });
  });
});

interface TransportReglages {
  definirReglages: (valeurs: Valeurs) => Promise<unknown>;
  retablirReglage: (nom: string) => Promise<unknown>;
}

describe("rubrique Général : transport (spec 62)", () => {
  afterEach(() => projets.definirClient(undefined));

  function transport(): TransportReglages {
    const module = projets as unknown as Partial<TransportReglages>;
    expect(typeof module.definirReglages).toBe("function");
    expect(typeof module.retablirReglage).toBe("function");
    return module as TransportReglages;
  }

  // Bug attrapé : un nom d'action ou d'argument qui ne correspond pas au graphe (« Action
  // inconnue », ou `valeurs` jeté par le schéma d'entrée) ; un refus du serveur avalé au lieu de
  // lever (l'interface annoncerait « Enregistré »).
  it("appelle definir_reglages et retablir_reglage avec leurs arguments", async () => {
    const { definirReglages, retablirReglage } = transport();
    const lus = { reglages: [], cles: [], versions: {}, ignores: [] };
    const wait = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, erreur: null, resultat: lus })
      .mockResolvedValueOnce({ ok: true, erreur: null, resultat: lus })
      .mockResolvedValueOnce({ ok: false, erreur: "Appels : 50 au plus.", resultat: null });
    projets.definirClient({ runs: { wait } });

    expect(await definirReglages({ MAX_APPELS_MODELE_PAR_TOUR: 3, MODEL: OPUS })).toEqual(lus);
    expect(await retablirReglage("MODEL")).toEqual(lus);
    const refuse = definirReglages({ MAX_APPELS_MODELE_PAR_TOUR: 51 });
    await expect(refuse).rejects.toThrow("50 au plus.");

    const entrees = wait.mock.calls.map((appel) => (appel[2] as { input: unknown }).input);
    expect(entrees[0]).toEqual({
      action: "definir_reglages",
      valeurs: { MAX_APPELS_MODELE_PAR_TOUR: 3, MODEL: OPUS },
    });
    expect(entrees[1]).toEqual({ action: "retablir_reglage", nom: "MODEL" });
  });
});
