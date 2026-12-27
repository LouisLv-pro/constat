import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";

// Spec 60 : catalogue de modèles dans la rubrique Modèles. Sans DOM de test, la rubrique est
// éprouvée par un module pur, chargé à l'exécution : tant qu'il manque, chaque test échoue, pas
// la compilation.
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - `features/parametres/catalogueModeles.ts`, module pur (spec 72 : le test du volet sans clé,
//   `voletFournisseur`, a disparu : un fournisseur sans clé n'a plus de carte) :
//   - `lignesCatalogue(modeles, options)` : `modeles` sont les entrées du catalogue ; `options`
//     porte `actifs` (les `id` cochés), `defaut` (le modèle par défaut du harnais), `recherche`,
//     `actifsSeulement` et `toutAfficher`. Rend `{lignes, reste}` : les lignes visibles, les
//     actives en tête (ordre du catalogue gardé dans chaque groupe), au plus 50 sans
//     `toutAfficher` ; `reste` le nombre de lignes masquées (le bouton « Afficher plus » s'affiche
//     quand `reste > 0`). Une ligne : `{id, nom, coche, grisee, raison}` ; `raison` dit pourquoi
//     la case est grisée, `null` sinon.
//   - `basculerModele({fournisseur, actifs, id, coche}, definir)` : appelle
//     `definir(fournisseur, liste)` (l'action `definir_modeles_actifs`) avec la liste des actifs
//     après le clic, et rend `{actifs, erreur}` : la liste après coup et `null`, ou, après un
//     refus, la liste d'avant (la case revient) et le message du refus (affiché en
//     `role="alert"`).
// - `lib/projets.ts` gagne `catalogueFournisseur(fournisseur, actualiser)` et
//   `definirModelesActifs(fournisseur, actifs)`, qui appellent les actions du même nom du graphe
//   `projet` (`catalogue_fournisseur`, `definir_modeles_actifs`).

type Fournisseur = "anthropic" | "openrouter" | "deepseek";

interface PrixCatalogue {
  entree: number;
  sortie: number;
  cache_lu?: number;
}

interface EntreeCatalogue {
  id: string;
  nom: string;
  contexte: number | null;
  prix: PrixCatalogue | null;
  outils: boolean | null;
  niveaux_reflexion: string[];
  reflexion_defaut: string | null;
}

interface CatalogueFournisseur {
  fournisseur: Fournisseur;
  mis_a_jour: string | null;
  modeles: EntreeCatalogue[];
  erreur: { classe: string; message: string } | null;
}

interface OptionsLignes {
  actifs: readonly string[];
  defaut: string;
  recherche: string;
  actifsSeulement: boolean;
  toutAfficher: boolean;
}

interface LigneCatalogue {
  id: string;
  nom: string;
  coche: boolean;
  grisee: boolean;
  raison: string | null;
}

interface Bascule {
  fournisseur: Fournisseur;
  actifs: readonly string[];
  id: string;
  coche: boolean;
}

type Definir = (fournisseur: Fournisseur, actifs: string[]) => Promise<unknown>;

interface ModuleCatalogue {
  lignesCatalogue: (
    modeles: EntreeCatalogue[],
    options: OptionsLignes,
  ) => { lignes: LigneCatalogue[]; reste: number };
  basculerModele: (
    bascule: Bascule,
    definir: Definir,
  ) => Promise<{ actifs: string[]; erreur: string | null }>;
}

const CHEMIN_CATALOGUE = "./catalogueModeles";

async function charger(): Promise<ModuleCatalogue> {
  const module = (await import(/* @vite-ignore */ CHEMIN_CATALOGUE)) as Partial<ModuleCatalogue>;
  expect(typeof module.lignesCatalogue).toBe("function");
  expect(typeof module.basculerModele).toBe("function");
  return module as ModuleCatalogue;
}

const DEFAUT = "openrouter:anthropic/claude-sonnet-5.5";

const entree = (
  id: string,
  nom: string,
  surcharges: Partial<EntreeCatalogue> = {},
): EntreeCatalogue => ({
  id,
  nom,
  contexte: 128_000,
  prix: { entree: 1, sortie: 2 },
  outils: true,
  niveaux_reflexion: [],
  reflexion_defaut: null,
  ...surcharges,
});

const SONNET = entree(DEFAUT, "Anthropic: Claude Sonnet 5.5");
const DEEPSEEK = entree("openrouter:deepseek/deepseek-v4", "DeepSeek: DeepSeek V4");
const LLAMA = entree("openrouter:meta-llama/llama-5-8b", "Meta: Llama 5 8B", { outils: false });
const HIVER = entree("openrouter:mistralai/mistral-large-2611", "Mistral Large Hiver");
const INCONNU = entree("openrouter:essai/outils-inconnus", "Essai inconnu", { outils: null });

// OpenRouter en compte des centaines : 120 lignes de remplissage, puis les modèles nommés.
const REMPLISSAGE = Array.from({ length: 120 }, (_, i) =>
  entree(`openrouter:essai/modele-${String(i).padStart(3, "0")}`, `Modèle d'essai ${i}`),
);
const OPENROUTER = [...REMPLISSAGE, SONNET, DEEPSEEK, LLAMA, HIVER, INCONNU];

const options = (surcharges: Partial<OptionsLignes> = {}): OptionsLignes => ({
  actifs: [DEFAUT],
  defaut: DEFAUT,
  recherche: "",
  actifsSeulement: false,
  toutAfficher: false,
  ...surcharges,
});

const catalogueLu = (fournisseur: Fournisseur): CatalogueFournisseur => ({
  fournisseur,
  mis_a_jour: "2026-12-13T10:00:00+00:00",
  modeles: [SONNET],
  erreur: null,
});

describe("rubrique Modèles : liste du catalogue (spec 60)", () => {
  // Bug attrapé : la recherche ne lit que le nom (ou que l'`id`), ou tient compte de la casse.
  it("la recherche filtre par nom et par id, sans tenir compte de la casse", async () => {
    const { lignesCatalogue } = await charger();

    const parNom = lignesCatalogue(OPENROUTER, options({ recherche: "hiver" }));
    expect(parNom.lignes.map((l) => l.id)).toEqual([HIVER.id]);
    const parId = lignesCatalogue(OPENROUTER, options({ recherche: "llama-5" }));
    expect(parId.lignes.map((l) => l.id)).toEqual([LLAMA.id]);
    const lesDeux = lignesCatalogue(OPENROUTER, options({ recherche: "DEEPSEEK" }));
    expect(lesDeux.lignes.map((l) => l.id)).toEqual([DEEPSEEK.id]);
    expect(lignesCatalogue(OPENROUTER, options({ recherche: "zzz-absent" })).lignes).toEqual([]);
  });

  // Bug attrapé : « actifs seulement » garde des lignes décochées ; les actifs noyés au milieu
  // de plusieurs centaines de lignes au lieu d'être en tête.
  it("« actifs seulement » ne garde que les cochés, et les actifs viennent en tête", async () => {
    const { lignesCatalogue } = await charger();
    const actifs = [HIVER.id, DEFAUT];

    const seuls = lignesCatalogue(OPENROUTER, options({ actifs, actifsSeulement: true }));
    expect(seuls.lignes.map((l) => l.id)).toEqual([DEFAUT, HIVER.id]);
    expect(seuls.lignes.every((l) => l.coche)).toBe(true);

    const tous = lignesCatalogue(OPENROUTER, options({ actifs }));
    expect(tous.lignes.slice(0, 2).map((l) => l.id)).toEqual([DEFAUT, HIVER.id]);
    expect(tous.lignes.slice(2).every((l) => !l.coche)).toBe(true);
    expect(tous.lignes[2]?.id).toBe(REMPLISSAGE[0]?.id);
  });

  // Bug attrapé : les centaines de lignes d'OpenRouter rendues d'un coup, ou la suite
  // inaccessible ; « Afficher plus » montré alors que tout tient.
  it("au-delà de 50 lignes, « Afficher plus » révèle la suite", async () => {
    const { lignesCatalogue } = await charger();

    const coupe = lignesCatalogue(OPENROUTER, options());
    expect(coupe.lignes).toHaveLength(50);
    expect(coupe.reste).toBe(OPENROUTER.length - 50);

    const entier = lignesCatalogue(OPENROUTER, options({ toutAfficher: true }));
    expect(entier.lignes).toHaveLength(OPENROUTER.length);
    expect(entier.reste).toBe(0);
    expect(new Set(entier.lignes.map((l) => l.id)).size).toBe(OPENROUTER.length);

    const cinquante = lignesCatalogue(OPENROUTER.slice(0, 50), options());
    expect(cinquante.reste).toBe(0);
    expect(lignesCatalogue(OPENROUTER, options({ recherche: "hiver" })).reste).toBe(0);
  });

  // Bug attrapé : un modèle sans outils activable (la conversation ne pourrait plus
  // interroger) ; le modèle par défaut décochable ; une case grisée sans raison ; un modèle aux
  // outils inconnus grisé à tort.
  it("un modèle sans outils et le modèle par défaut ont une case grisée avec leur raison", async () => {
    const { lignesCatalogue } = await charger();

    const { lignes } = lignesCatalogue(OPENROUTER, options({ toutAfficher: true }));
    const parId = new Map(lignes.map((l) => [l.id, l]));

    const llama = parId.get(LLAMA.id);
    expect(llama?.grisee).toBe(true);
    expect(llama?.coche).toBe(false);
    expect(llama?.raison).toMatch(/appelle pas d.outils/);
    const defaut = parId.get(DEFAUT);
    expect(defaut?.grisee).toBe(true);
    expect(defaut?.coche).toBe(true);
    expect(defaut?.raison?.toLowerCase()).toContain("défaut");
    for (const id of [INCONNU.id, DEEPSEEK.id, HIVER.id]) {
      expect(parId.get(id)?.grisee).toBe(false);
      expect(parId.get(id)?.raison).toBeNull();
    }
  });
});

describe("rubrique Modèles : cocher et décocher (spec 60)", () => {
  const trie = (liste: readonly string[]) => [...liste].sort();

  // Bug attrapé : la liste envoyée ne contient que le modèle cliqué (les autres actifs seraient
  // désactivés) ; décocher n'enlève pas le modèle ; la liste locale ne suit pas l'envoi.
  it("cocher puis décocher appelle definir_modeles_actifs avec la liste attendue", async () => {
    const { basculerModele } = await charger();
    const definir = vi.fn<Definir>(async () => []);

    const coche = await basculerModele(
      { fournisseur: "openrouter", actifs: [DEFAUT], id: HIVER.id, coche: true },
      definir,
    );
    expect(definir).toHaveBeenCalledTimes(1);
    expect(definir.mock.calls[0]?.[0]).toBe("openrouter");
    expect(trie(definir.mock.calls[0]?.[1] ?? [])).toEqual(trie([DEFAUT, HIVER.id]));
    expect(trie(coche.actifs)).toEqual(trie([DEFAUT, HIVER.id]));
    expect(coche.erreur).toBeNull();

    const decoche = await basculerModele(
      { fournisseur: "openrouter", actifs: coche.actifs, id: HIVER.id, coche: false },
      definir,
    );
    expect(definir).toHaveBeenCalledTimes(2);
    expect(definir.mock.calls[1]?.[1]).toEqual([DEFAUT]);
    expect(decoche.actifs).toEqual([DEFAUT]);
    expect(decoche.erreur).toBeNull();
  });

  // Bug attrapé : après un refus, la case reste dans l'état cliqué (l'interface ment sur ce
  // qui est actif) ; le refus avalé sans message.
  it("un refus rend son message et la case revient", async () => {
    const { basculerModele } = await charger();
    const refus = "Modèle refusé : il n'appelle pas d'outils.";
    const definir = vi.fn<Definir>(async () => {
      throw new projets.ErreurProjet(refus);
    });

    const resultat = await basculerModele(
      { fournisseur: "openrouter", actifs: [DEFAUT], id: LLAMA.id, coche: true },
      definir,
    );

    expect(definir).toHaveBeenCalledTimes(1);
    expect(resultat.actifs).toEqual([DEFAUT]);
    expect(resultat.erreur).toBe(refus);
  });
});

interface TransportCatalogue {
  catalogueFournisseur: (fournisseur: Fournisseur, actualiser: boolean) => Promise<unknown>;
  definirModelesActifs: (fournisseur: Fournisseur, actifs: string[]) => Promise<unknown>;
}

describe("rubrique Modèles : transport (spec 60)", () => {
  afterEach(() => projets.definirClient(undefined));

  function transport(): TransportCatalogue {
    const module = projets as unknown as Partial<TransportCatalogue>;
    expect(typeof module.catalogueFournisseur).toBe("function");
    expect(typeof module.definirModelesActifs).toBe("function");
    return module as TransportCatalogue;
  }

  // Bug attrapé : un nom d'action ou d'argument qui ne correspond pas au graphe (« Action
  // inconnue » ou liste ignorée) ; `actualiser` jamais transmis (le catalogue ne se rafraîchit
  // pas) ; un refus du graphe avalé au lieu de lever (la case ne reviendrait pas).
  it("appelle catalogue_fournisseur et definir_modeles_actifs avec leurs arguments", async () => {
    const { catalogueFournisseur, definirModelesActifs } = transport();
    const wait = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, erreur: null, resultat: catalogueLu("anthropic") })
      .mockResolvedValueOnce({ ok: true, erreur: null, resultat: [] })
      .mockResolvedValueOnce({ ok: false, erreur: "Modèle par défaut.", resultat: null });
    projets.definirClient({ runs: { wait } });

    expect(await catalogueFournisseur("anthropic", true)).toEqual(catalogueLu("anthropic"));
    await definirModelesActifs("openrouter", [DEFAUT, HIVER.id]);
    await expect(definirModelesActifs("openrouter", [])).rejects.toThrow("Modèle par défaut.");

    const entrees = wait.mock.calls.map((appel) => (appel[2] as { input: unknown }).input);
    expect(entrees[0]).toEqual({
      action: "catalogue_fournisseur",
      fournisseur: "anthropic",
      actualiser: true,
    });
    expect(entrees[1]).toEqual({
      action: "definir_modeles_actifs",
      fournisseur: "openrouter",
      actifs: [DEFAUT, HIVER.id],
    });
  });
});
