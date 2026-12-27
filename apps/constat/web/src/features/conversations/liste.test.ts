import { afterEach, describe, expect, it, vi } from "vitest";
import type { Conversation } from "@/lib/conversations";

// Spec 46, liste des conversations (`features/conversations/liste.ts`) : épinglés en tête,
// archivage + bandeau « Annuler » 5 secondes, fusion de pages sans doublon, filtre titre sans
// casse ni accent, touche Entrée pour chercher, pastille de tour en cours sur un autre fil.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/conversations/liste.ts` :
// - `DUREE_ANNULATION_ARCHIVE_MS` : 5000 ;
// - `organiserConversations(conversations, { filtre?, voirArchivees? })` : rend
//   `{ epinglees, autres }` (triées par `misAJour` décroissant). Par défaut (`voirArchivees: false`),
//   exclut `archive === true` ; avec `voirArchivees: true`, ne montre que les archivées. Le filtre
//   porte sur `titre`, sans casse ni accent ;
// - `appliquerArchivage(conversations, id, archive)` : rend une nouvelle liste avec `archive` mis
//   à jour sur `id` ;
// - `creerAnnulationArchivage({ archiver, delaiMs? })` : `{ archiver(conversation), annuler(),
//   bandeau(), fermer() }`. `archiver` appelle `archiver(id, true)`, expose un bandeau portant
//   « Conversation archivée. » qui disparaît au bout de 5 s ; `annuler()` avant 5 s rappelle
//   `archiver(id, false)` et efface le bandeau ;
// - `fusionnerPages(existantes, suivantes)` : concatène la page suivante sans doublon d'`id`,
//   sans modifier les tableaux reçus ;
// - `actionToucheFiltre(touche, valeur)` : `Enter` (hors composition) rend
//   `{ action: "chercher", requete }` si >= 3 caractères utiles, sinon `{ action: "refuser", message }` ;
//   autre touche ou composition -> `{ action: "aucune" }` ;
// - `messageResultatsRecherche(resultats)` : phrase non vide quand la recherche ne rend rien,
//   `null` sinon ;
// - suivi des tours en cours (changer de fil n'arrête pas le tour, pastille visible sur un autre fil) :
//   `etatToursInitial(filAffiche?)`, `marquerEnCours(etat, id)`, `marquerTermine(etat, id)`,
//   `changerFilAffiche(etat, autreId)`, `aPastilleEnCours(etat, conversation)`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface ConversationListe extends Conversation {
  titreSaisi?: boolean;
  epingle?: boolean;
  archive?: boolean;
  enCours?: boolean;
}

interface BandeauArchivage {
  id: string;
  message: string;
}

interface ControleurArchivage {
  archiver: (conversation: Pick<ConversationListe, "id" | "titre">) => Promise<void>;
  annuler: () => Promise<void>;
  bandeau: () => BandeauArchivage | null;
  fermer: () => void;
}

type ActionFiltre =
  | { action: "chercher"; requete: string }
  | { action: "refuser"; message: string }
  | { action: "aucune" };

interface EtatTours {
  filAffiche: string | null;
  enCours: readonly string[];
}

interface ModuleListe {
  DUREE_ANNULATION_ARCHIVE_MS: number;
  organiserConversations: (
    conversations: readonly ConversationListe[],
    options?: { filtre?: string; voirArchivees?: boolean },
  ) => { epinglees: ConversationListe[]; autres: ConversationListe[] };
  appliquerArchivage: (
    conversations: readonly ConversationListe[],
    id: string,
    archive: boolean,
  ) => ConversationListe[];
  creerAnnulationArchivage: (options: {
    archiver: (id: string, archive: boolean) => Promise<void> | void;
    delaiMs?: number;
  }) => ControleurArchivage;
  fusionnerPages: (
    existantes: readonly ConversationListe[],
    suivantes: readonly ConversationListe[],
  ) => ConversationListe[];
  actionToucheFiltre: (
    touche: { key: string; isComposing?: boolean },
    valeur: string,
  ) => ActionFiltre;
  messageResultatsRecherche: (resultats: readonly unknown[]) => string | null;
  etatToursInitial: (filAffiche?: string | null) => EtatTours;
  marquerEnCours: (etat: EtatTours, id: string) => EtatTours;
  marquerTermine: (etat: EtatTours, id: string) => EtatTours;
  changerFilAffiche: (etat: EtatTours, autreId: string | null) => EtatTours;
  aPastilleEnCours: (
    etat: EtatTours,
    conversation: Pick<ConversationListe, "id" | "enCours">,
  ) => boolean;
}

const CHEMIN = "./liste";

async function charger(): Promise<ModuleListe> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleListe;
}

function conv(
  id: string,
  titre: string,
  jour: number,
  extra: Partial<ConversationListe> = {},
): ConversationListe {
  return {
    id,
    titre,
    misAJour: new Date(Date.UTC(2026, 10, jour)).toISOString(),
    ...extra,
  };
}

afterEach(() => vi.useRealTimers());

describe("organiserConversations (épinglés, archivés, filtre)", () => {
  // Bug attrapé : un fil épinglé ancien passe derrière un fil récent non épinglé, ou n'est pas
  // séparé pour son intertitre.
  it("sépare les fils épinglés en premier et trie chaque groupe du plus récent au plus ancien", async () => {
    const { organiserConversations } = await charger();
    const liste = [
      conv("a", "Récente normale", 20),
      conv("b", "Ancienne épinglée", 5, { epingle: true }),
      conv("c", "Moyenne normale", 12),
      conv("d", "Récente épinglée", 15, { epingle: true }),
    ];

    const rangee = organiserConversations(liste);

    expect(rangee.epinglees.map((c) => c.id)).toEqual(["d", "b"]);
    expect(rangee.autres.map((c) => c.id)).toEqual(["a", "c"]);
  });

  // Bug attrapé : un fil archivé reste visible par défaut, ou le filtre « Archivées » ne le montre pas.
  it("masque les fils archivés par défaut et les montre avec le filtre Archivées", async () => {
    const { organiserConversations } = await charger();
    const liste = [
      conv("a", "Active", 10),
      conv("b", "Archivée", 12, { archive: true }),
      conv("c", "Épinglée archivée", 15, { epingle: true, archive: true }),
    ];

    const actives = organiserConversations(liste);
    expect([...actives.epinglees, ...actives.autres].map((c) => c.id)).toEqual(["a"]);

    const archivees = organiserConversations(liste, { voirArchivees: true });
    expect([...archivees.epinglees, ...archivees.autres].map((c) => c.id)).toEqual(["c", "b"]);
  });

  // Bug attrapé : le filtre sur le titre est sensible à la casse ou aux accents (« ete » rate « Été »).
  it("filtre sur le titre sans casse ni accent, dans les épinglés comme dans les autres", async () => {
    const { organiserConversations } = await charger();
    const liste = [
      conv("1", "Marge par région, Été", 10, { epingle: true }),
      conv("2", "Bilan RÉGIONAL T3", 12),
      conv("3", "Stocks entrepôt", 14),
    ];

    const trouvees = organiserConversations(liste, { filtre: "region" });

    expect(trouvees.epinglees.map((c) => c.id)).toEqual(["1"]);
    expect(trouvees.autres.map((c) => c.id)).toEqual(["2"]);
  });
});

describe("archiver et bandeau Annuler (5 secondes)", () => {
  // Bug attrapé : archiver ne retire pas le fil de la liste active, ou « Annuler » ne le ramène pas.
  it("archiver retire le fil et Annuler avant 5 secondes le ramène", async () => {
    vi.useFakeTimers();
    const {
      DUREE_ANNULATION_ARCHIVE_MS,
      appliquerArchivage,
      creerAnnulationArchivage,
      organiserConversations,
    } = await charger();
    expect(DUREE_ANNULATION_ARCHIVE_MS).toBe(5000);

    let liste = [conv("1", "Marge T3", 10), conv("2", "Ventes T3", 11)];
    const appelArchiver = vi.fn((id: string, archive: boolean) => {
      liste = appliquerArchivage(liste, id, archive);
    });
    const controleur = creerAnnulationArchivage({ archiver: appelArchiver });

    await controleur.archiver(liste[0]!);

    expect(organiserConversations(liste).autres.map((c) => c.id)).toEqual(["2"]);
    expect(controleur.bandeau()).not.toBeNull();
    expect(controleur.bandeau()?.message).toContain("Conversation archivée");

    vi.advanceTimersByTime(4999);
    expect(controleur.bandeau()).not.toBeNull();

    await controleur.annuler();

    expect(appelArchiver).toHaveBeenLastCalledWith("1", false);
    expect(controleur.bandeau()).toBeNull();
    expect(organiserConversations(liste).autres.map((c) => c.id)).toEqual(["2", "1"]);
  });

  // Bug attrapé : le bandeau reste indéfiniment au lieu de disparaître après 5 secondes, ou
  // un clic tardif désarchive quand même.
  it("ferme le bandeau après 5 secondes et ignore alors Annuler", async () => {
    vi.useFakeTimers();
    const { creerAnnulationArchivage } = await charger();
    const appelArchiver = vi.fn();
    const controleur = creerAnnulationArchivage({ archiver: appelArchiver });

    await controleur.archiver({ id: "1", titre: "Marge T3" });
    vi.advanceTimersByTime(5000);

    expect(controleur.bandeau()).toBeNull();
    await controleur.annuler();
    expect(appelArchiver).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : archiver une seconde conversation ne réinitialise pas le délai de 5 s, ou
  // Annuler restaure la première au lieu de la dernière.
  it("un second archivage remplace le bandeau et repart pour 5 secondes", async () => {
    vi.useFakeTimers();
    const { creerAnnulationArchivage } = await charger();
    const appelArchiver = vi.fn();
    const controleur = creerAnnulationArchivage({ archiver: appelArchiver });

    await controleur.archiver({ id: "1", titre: "Première" });
    vi.advanceTimersByTime(3000);
    await controleur.archiver({ id: "2", titre: "Seconde" });
    vi.advanceTimersByTime(3000);

    expect(controleur.bandeau()?.id).toBe("2");
    await controleur.annuler();
    expect(appelArchiver).toHaveBeenLastCalledWith("2", false);
  });
});

describe("fusionnerPages (Voir plus sans doublon)", () => {
  // Bug attrapé : si un fil glisse entre la page 1 et la page 2 pendant le défilement, il
  // apparaît deux fois dans la liste (et provoque une collision de clé React).
  it("ajoute la page suivante sans doublon et sans modifier les tableaux reçus", async () => {
    const { fusionnerPages } = await charger();
    const page1 = [conv("1", "Fil 1", 30), conv("2", "Fil 2", 29), conv("3", "Fil 3", 28)];
    const page2 = [conv("3", "Fil 3 mis à jour", 28), conv("4", "Fil 4", 27)];

    const fusion = fusionnerPages(page1, page2);

    expect(fusion.map((c) => c.id)).toEqual(["1", "2", "3", "4"]);
    expect(page1).toHaveLength(3);
    expect(page2).toHaveLength(2);
  });
});

describe("actionToucheFiltre et messageResultatsRecherche", () => {
  // Bug attrapé : Entrée dans le filtre ne lance pas la recherche dans les messages.
  it("Entrée avec 3 caractères ou plus lance la recherche dans les messages", async () => {
    const { actionToucheFiltre } = await charger();

    expect(actionToucheFiltre({ key: "Enter" }, "  marge  ")).toEqual({
      action: "chercher",
      requete: "marge",
    });
  });

  // Bug attrapé : Entrée avec moins de 3 caractères lance une recherche ou reste silencieux.
  it("Entrée avec moins de 3 caractères refuse avec une phrase", async () => {
    const { actionToucheFiltre } = await charger();

    const resultat = actionToucheFiltre({ key: "Enter" }, "ca");

    expect(resultat.action).toBe("refuser");
    if (resultat.action === "refuser") {
      expect(resultat.message.trim()).not.toBe("");
    }
  });

  // Bug attrapé : valider un accent en cours de composition IME déclenche la recherche, ou toute
  // frappe ordinaire lance une recherche serveur.
  it("n'agit pas pendant une composition ni sur les autres touches", async () => {
    const { actionToucheFiltre } = await charger();

    expect(actionToucheFiltre({ key: "Enter", isComposing: true }, "marge")).toEqual({
      action: "aucune",
    });
    expect(actionToucheFiltre({ key: "a" }, "marge")).toEqual({ action: "aucune" });
  });

  // Bug attrapé : une recherche sans résultat laisse une zone vide au lieu d'afficher une phrase.
  it("donne une phrase quand aucun résultat n'est trouvé et null sinon", async () => {
    const { messageResultatsRecherche } = await charger();

    const vide = messageResultatsRecherche([]);
    expect(vide).not.toBeNull();
    expect(vide?.trim()).not.toBe("");
    expect(messageResultatsRecherche([{ id: "1" }])).toBeNull();
  });
});

describe("pastille d'un fil au tour en cours", () => {
  // Bug attrapé : changer de fil efface l'état « en cours » du fil quitté, ou la pastille ne
  // s'affiche que pour le fil ouvert.
  it("un fil au tour en cours garde sa pastille quand un autre fil est affiché", async () => {
    const {
      etatToursInitial,
      marquerEnCours,
      changerFilAffiche,
      marquerTermine,
      aPastilleEnCours,
    } = await charger();

    let etat = etatToursInitial("fil-a");
    etat = marquerEnCours(etat, "fil-a");
    etat = changerFilAffiche(etat, "fil-b");

    expect(etat.filAffiche).toBe("fil-b");
    expect(aPastilleEnCours(etat, { id: "fil-a" })).toBe(true);
    expect(aPastilleEnCours(etat, { id: "fil-b" })).toBe(false);

    etat = marquerTermine(etat, "fil-a");
    expect(aPastilleEnCours(etat, { id: "fil-a" })).toBe(false);
  });

  // Bug attrapé : la fin d'un tour efface toutes les pastilles au lieu du seul fil terminé, ou
  // l'état « busy » lu sur le serveur est ignoré au chargement.
  it("suit plusieurs fils en parallèle et respecte aussi l'état enCours venu du serveur", async () => {
    const { etatToursInitial, marquerEnCours, marquerTermine, aPastilleEnCours } = await charger();

    let etat = etatToursInitial("fil-c");
    etat = marquerEnCours(etat, "fil-a");
    etat = marquerEnCours(etat, "fil-b");
    etat = marquerTermine(etat, "fil-a");

    expect(aPastilleEnCours(etat, { id: "fil-a" })).toBe(false);
    expect(aPastilleEnCours(etat, { id: "fil-b" })).toBe(true);
    expect(aPastilleEnCours(etat, { id: "fil-serveur", enCours: true })).toBe(true);
  });
});
