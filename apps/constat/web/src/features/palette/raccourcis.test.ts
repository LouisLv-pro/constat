import { describe, expect, it } from "vitest";

// Spec 43, « Raccourcis » : correspondance des raccourcis (macOS et Windows/Linux), blocage en
// boîte de dialogue, blocage des touches seules (`?`) dans un champ, formatage, et cycle `F6` /
// `⇧F6` sur les quatre zones accessibles.
//
// Forme fixée par ces tests (module pur `features/palette/raccourcis.ts`) :
// - `ToucheClavier` : `{ key, metaKey, ctrlKey, altKey, shiftKey, isComposing? }` (compatible
//   avec un `KeyboardEvent`) ;
// - `correspondRaccourci(raccourci, touche, mac)` : vrai si `touche` correspond au raccourci
//   canonique (`"Mod+K"`, `"Mod+Shift+N"`, `"F6"`, `"Shift+F6"`, `"?"`...) sur la plateforme ;
// - `estDansUnChamp(cible)` : vrai pour `INPUT`, `TEXTAREA`, `SELECT` ou `isContentEditable` ;
// - `resoudreRaccourci(commandes, touche, contexte)` avec `contexte = { mac, dansUnChamp,
//   dialogueOuvert, etat }` : rend la commande disponible qui correspond, ou `null` ;
// - `formaterRaccourci(raccourci, mac)` : libellé affiché à l'utilisateur (`⌘` sur macOS, `Ctrl`
//   sur Windows/Linux) ;
// - `ZONES_NAVIGATION` : `["barre", "conversation", "saisie", "support"]` ;
// - `NOMS_ZONES` : dictionnaire `IdZone -> string` (nom accessible non vide par zone) ;
// - `zoneSuivante(courante, presentes, direction)` : rend l'id de la zone suivante (ou précédente)
//   dans l'ordre de `ZONES_NAVIGATION`, en sautant les zones absentes, ou `null` si aucune.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type IdZone = "barre" | "conversation" | "saisie" | "support";

interface ToucheClavier {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  isComposing?: boolean;
}

interface EtatCommandes {
  projetOuvert: boolean;
  supportAffiche: boolean;
  tourEnCours: boolean;
  fileNonVide: boolean;
  aDernierMessage: boolean;
  versionSupport: number;
  nombreVersionsSupport: number;
  paletteOuverte: boolean;
}

interface Commande {
  id: string;
  libelle: string;
  groupe: string;
  motsCles: readonly string[];
  raccourci: string | null;
  disponible: (etat: EtatCommandes) => boolean;
  lancer: () => void;
}

interface ContexteRaccourci {
  mac: boolean;
  dansUnChamp: boolean;
  dialogueOuvert: boolean;
  etat: EtatCommandes;
}

interface ModuleRaccourcis {
  correspondRaccourci: (raccourci: string, touche: ToucheClavier, mac: boolean) => boolean;
  estDansUnChamp: (cible: { tagName?: string; isContentEditable?: boolean } | null) => boolean;
  resoudreRaccourci: (
    commandes: readonly Commande[],
    touche: ToucheClavier,
    contexte: ContexteRaccourci,
  ) => Commande | null;
  formaterRaccourci: (raccourci: string, mac: boolean) => string;
  ZONES_NAVIGATION: readonly IdZone[];
  NOMS_ZONES: Record<IdZone, string>;
  zoneSuivante: (
    courante: IdZone | null,
    presentes: readonly IdZone[],
    direction: "suivante" | "precedente",
  ) => IdZone | null;
}

const CHEMIN = "./raccourcis";

async function charger(): Promise<ModuleRaccourcis> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleRaccourcis;
}

function touche(key: string, mod: Partial<Omit<ToucheClavier, "key">> = {}): ToucheClavier {
  return {
    key,
    metaKey: false,
    ctrlKey: false,
    altKey: false,
    shiftKey: false,
    isComposing: false,
    ...mod,
  };
}

const ETAT_ACTIF: EtatCommandes = {
  projetOuvert: true,
  supportAffiche: true,
  tourEnCours: true,
  fileNonVide: false,
  aDernierMessage: false,
  versionSupport: 2,
  nombreVersionsSupport: 3,
  paletteOuverte: false,
};

function commandeTest(
  id: string,
  raccourci: string | null,
  disponible: (etat: EtatCommandes) => boolean = () => true,
): Commande {
  return {
    id,
    libelle: id,
    groupe: "Navigation",
    motsCles: [],
    raccourci,
    disponible,
    lancer: () => {},
  };
}

const COMMANDES: Commande[] = [
  commandeTest("palette.ouvrir", "Mod+K", (e) => !e.paletteOuverte),
  commandeTest("parametres.ouvrir", "Mod+,"),
  commandeTest("conversation.nouvelle", "Mod+N", (e) => e.projetOuvert),
  commandeTest("projet.nouveau", "Mod+Shift+N"),
  commandeTest("conversation.arreter", "Mod+.", (e) => e.projetOuvert && e.tourEnCours),
  commandeTest("support.pleinEcran", "Mod+Shift+F", (e) => e.projetOuvert && e.supportAffiche),
  commandeTest("navigation.zoneSuivante", "F6"),
  commandeTest("navigation.zonePrecedente", "Shift+F6"),
  commandeTest("raccourcis.aide", "?"),
];

describe("correspondRaccourci et plateforme (macOS / Windows-Linux)", () => {
  // Bug attrapé : `Ctrl` utilisé sur macOS ou `⌘` sur Windows/Linux, ou casse de la lettre non
  // normalisée (avec Shift, `event.key` vaut `"N"` ou `"F"`).
  it("reconnaît ⌘ sur macOS et Ctrl sur Windows/Linux, et distingue Shift", async () => {
    const { correspondRaccourci } = await charger();

    expect(correspondRaccourci("Mod+K", touche("k", { metaKey: true }), true)).toBe(true);
    expect(correspondRaccourci("Mod+K", touche("k", { ctrlKey: true }), true)).toBe(false);
    expect(correspondRaccourci("Mod+K", touche("k", { ctrlKey: true }), false)).toBe(true);
    expect(correspondRaccourci("Mod+K", touche("k", { metaKey: true }), false)).toBe(false);

    // Mod+Shift+N ne se confond pas avec Mod+N.
    expect(
      correspondRaccourci("Mod+Shift+N", touche("N", { metaKey: true, shiftKey: true }), true),
    ).toBe(true);
    expect(correspondRaccourci("Mod+N", touche("N", { metaKey: true, shiftKey: true }), true)).toBe(
      false,
    );
    expect(correspondRaccourci("Mod+Shift+N", touche("n", { metaKey: true }), true)).toBe(false);
  });

  // Bug attrapé : sur un clavier AZERTY ou QWERTY, taper `?` porte `shiftKey: true` ; un test
  // naïf `!shiftKey` casserait l'aide des raccourcis partout.
  it("reconnaît `?` avec ou sans shiftKey, mais pas avec ⌘/Ctrl/Alt", async () => {
    const { correspondRaccourci } = await charger();

    expect(correspondRaccourci("?", touche("?", { shiftKey: true }), true)).toBe(true);
    expect(correspondRaccourci("?", touche("?", { shiftKey: false }), false)).toBe(true);
    expect(correspondRaccourci("?", touche("?", { metaKey: true, shiftKey: true }), true)).toBe(
      false,
    );
    expect(correspondRaccourci("?", touche("?", { ctrlKey: true }), false)).toBe(false);
  });

  // Bug attrapé : l'affichage montre `⌘` sous Windows/Linux ou `Mod+` brut dans l'interface.
  it("formate un raccourci avec ⌘ sur macOS et Ctrl sur Windows/Linux", async () => {
    const { formaterRaccourci } = await charger();

    expect(formaterRaccourci("Mod+K", true)).toBe("⌘K");
    expect(formaterRaccourci("Mod+Shift+N", true)).toBe("⌘⇧N");
    expect(formaterRaccourci("Shift+F6", true)).toBe("⇧F6");
    expect(formaterRaccourci("?", true)).toBe("?");

    const winK = formaterRaccourci("Mod+K", false);
    expect(winK).toContain("Ctrl");
    expect(winK).toContain("K");
    expect(winK).not.toContain("⌘");
    expect(winK).not.toContain("Mod");
  });
});

describe("resoudreRaccourci : champ de saisie (`?` et `⌘K`), boîte de dialogue, disponibilité", () => {
  // Bug attrapé : taper `?` dans la zone de saisie du message ouvre la boîte d'aide au lieu de
  // laisser taper le point d'interrogation (critère de la spec 43).
  it("laisse `?` taper dans un champ de saisie, et ouvre l'aide hors d'un champ", async () => {
    const { resoudreRaccourci } = await charger();
    const base: ContexteRaccourci = {
      mac: true,
      dansUnChamp: false,
      dialogueOuvert: false,
      etat: ETAT_ACTIF,
    };

    expect(
      resoudreRaccourci(COMMANDES, touche("?", { shiftKey: true }), { ...base, dansUnChamp: true }),
    ).toBeNull();
    expect(
      resoudreRaccourci(COMMANDES, touche("?", { shiftKey: true }), { ...base, dansUnChamp: false })
        ?.id,
    ).toBe("raccourcis.aide");
  });

  // Bug attrapé : `estDansUnChamp` oublie `TEXTAREA` ou `contentEditable`, ou bloque sur un bouton.
  it("distingue les champs de saisie des autres éléments", async () => {
    const { estDansUnChamp } = await charger();

    expect(estDansUnChamp({ tagName: "TEXTAREA" })).toBe(true);
    expect(estDansUnChamp({ tagName: "INPUT" })).toBe(true);
    expect(estDansUnChamp({ tagName: "SELECT" })).toBe(true);
    expect(estDansUnChamp({ tagName: "DIV", isContentEditable: true })).toBe(true);
    expect(estDansUnChamp({ tagName: "BUTTON" })).toBe(false);
    expect(estDansUnChamp({ tagName: "DIV", isContentEditable: false })).toBe(false);
    expect(estDansUnChamp(null)).toBe(false);
  });

  // Bug attrapé : `⌘K` ne fonctionne pas depuis la saisie du message (la spec exige qu'il l'ouvre
  // partout, y compris depuis la saisie).
  it("ouvre la palette sur ⌘K (ou Ctrl+K) même depuis un champ de saisie", async () => {
    const { resoudreRaccourci } = await charger();

    expect(
      resoudreRaccourci(COMMANDES, touche("k", { metaKey: true }), {
        mac: true,
        dansUnChamp: true,
        dialogueOuvert: false,
        etat: ETAT_ACTIF,
      })?.id,
    ).toBe("palette.ouvrir");

    expect(
      resoudreRaccourci(COMMANDES, touche("k", { ctrlKey: true }), {
        mac: false,
        dansUnChamp: true,
        dialogueOuvert: false,
        etat: ETAT_ACTIF,
      })?.id,
    ).toBe("palette.ouvrir");
  });

  // Bug attrapé : un raccourci (`⌘N`, `⌘,`, `⌘K`, `?`, `F6`) se déclenche alors que les Paramètres,
  // la palette ou une confirmation de suppression sont ouverts (critère de la spec 43).
  it("ne déclenche aucun raccourci quand une boîte de dialogue est ouverte", async () => {
    const { resoudreRaccourci } = await charger();
    const contexte: ContexteRaccourci = {
      mac: true,
      dansUnChamp: false,
      dialogueOuvert: true,
      etat: ETAT_ACTIF,
    };

    for (const evenement of [
      touche("k", { metaKey: true }),
      touche(",", { metaKey: true }),
      touche("n", { metaKey: true }),
      touche("N", { metaKey: true, shiftKey: true }),
      touche("?", { shiftKey: true }),
      touche("F6"),
    ]) {
      expect(resoudreRaccourci(COMMANDES, evenement, contexte)).toBeNull();
    }
  });

  // Bug attrapé : un raccourci déclenche une commande indisponible (ex. plein écran sans support,
  // arrêt sans tour en cours), ou se déclenche pendant une composition IME.
  it("ignore une commande indisponible ou une touche en cours de composition", async () => {
    const { resoudreRaccourci } = await charger();

    expect(
      resoudreRaccourci(COMMANDES, touche("F", { metaKey: true, shiftKey: true }), {
        mac: true,
        dansUnChamp: false,
        dialogueOuvert: false,
        etat: { ...ETAT_ACTIF, supportAffiche: false },
      }),
    ).toBeNull();

    expect(
      resoudreRaccourci(COMMANDES, touche(".", { metaKey: true }), {
        mac: true,
        dansUnChamp: false,
        dialogueOuvert: false,
        etat: { ...ETAT_ACTIF, tourEnCours: false },
      }),
    ).toBeNull();

    expect(
      resoudreRaccourci(COMMANDES, touche("k", { metaKey: true, isComposing: true }), {
        mac: true,
        dansUnChamp: true,
        dialogueOuvert: false,
        etat: ETAT_ACTIF,
      }),
    ).toBeNull();
  });
});

describe("F6 et ⇧F6 : cycle des quatre zones accessibles", () => {
  // Bug attrapé : les quatre zones ne sont pas dans l'ordre de la spec (barre, conversation,
  // saisie, support), ou une zone manque de nom accessible.
  it("déclare les quatre zones dans l'ordre avec un nom accessible pour chacune", async () => {
    const { ZONES_NAVIGATION, NOMS_ZONES } = await charger();

    expect(ZONES_NAVIGATION).toEqual(["barre", "conversation", "saisie", "support"]);
    for (const id of ZONES_NAVIGATION) {
      expect(NOMS_ZONES[id].trim()).not.toBe("");
    }
  });

  // Bug attrapé : F6 saute une zone présente, ne boucle pas en fin de liste, ou ⇧F6 avance au lieu
  // de reculer.
  it("parcourt les quatre zones dans l'ordre avec F6 et en sens inverse avec ⇧F6", async () => {
    const { zoneSuivante } = await charger();
    const toutes: IdZone[] = ["barre", "conversation", "saisie", "support"];

    expect(zoneSuivante("barre", toutes, "suivante")).toBe("conversation");
    expect(zoneSuivante("conversation", toutes, "suivante")).toBe("saisie");
    expect(zoneSuivante("saisie", toutes, "suivante")).toBe("support");
    expect(zoneSuivante("support", toutes, "suivante")).toBe("barre");

    expect(zoneSuivante("barre", toutes, "precedente")).toBe("support");
    expect(zoneSuivante("support", toutes, "precedente")).toBe("saisie");
    expect(zoneSuivante("saisie", toutes, "precedente")).toBe("conversation");
    expect(zoneSuivante("conversation", toutes, "precedente")).toBe("barre");
  });

  // Bug attrapé : quand le panneau du support est fermé (ou la barre repliée), F6 s'arrête ou
  // vise la zone absente (critère de la spec 43).
  it("saute une zone absente (panneau du support fermé, ou barre repliée)", async () => {
    const { zoneSuivante } = await charger();
    const sansSupport: IdZone[] = ["barre", "conversation", "saisie"];

    expect(zoneSuivante("saisie", sansSupport, "suivante")).toBe("barre");
    expect(zoneSuivante("barre", sansSupport, "precedente")).toBe("saisie");

    // Barre repliée et panneau fermé : alterne conversation et saisie.
    const centrales: IdZone[] = ["saisie", "conversation"]; // ordre quelconque en entrée
    expect(zoneSuivante("conversation", centrales, "suivante")).toBe("saisie");
    expect(zoneSuivante("saisie", centrales, "suivante")).toBe("conversation");
  });

  // Bug attrapé : focus initial hors zone (`null`) ou dans une zone fermée depuis lève ou rend
  // `undefined` ; aucune zone présente lève.
  it("gère un focus hors zone, une zone disparue, et l'absence totale de zone", async () => {
    const { zoneSuivante } = await charger();
    const sansSupport: IdZone[] = ["barre", "conversation", "saisie"];

    expect(zoneSuivante(null, sansSupport, "suivante")).toBe("barre");
    expect(zoneSuivante(null, sansSupport, "precedente")).toBe("saisie");
    expect(zoneSuivante("support", sansSupport, "suivante")).toBe("barre");
    expect(zoneSuivante("barre", [], "suivante")).toBeNull();
  });
});
