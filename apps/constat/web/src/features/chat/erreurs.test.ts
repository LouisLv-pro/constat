import { describe, expect, it } from "vitest";
import { messageEchecAssistant } from "@/lib/cles";

// Spec 09, « Erreurs classées » : ce que l'interface affiche pour l'état `erreur` du fil
// (`{ classe, message, reessayable, remise_a }`, posé par l'agent).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/erreurs.ts` :
// - `CLASSES_ERREUR` : les huit classes du tableau de la spec ;
// - `affichageErreur(erreur)` : `{ phrase, detail, reessayer, lienCles }` ;
//   `phrase` : phrase fixe de la classe (non vide, propre à elle) ; `detail` : le `message` de
//   l'état, tel quel (le message du fournisseur, que l'agent a déjà nettoyé) ; `reessayer` :
//   bouton « Réessayer », selon le tableau (la classe décide, pas le champ `reessayable`) ;
//   `lienCles` : lien direct vers Paramètres, Clés (vrai pour `cle_absente` seulement) ;
// - `erreurDeEtat(valeurs)` : lit `valeurs.erreur` d'un état de fil et rend l'erreur, ou `null`
//   (clé absente, `null`, forme illisible ou classe inconnue : jamais une exception) ;
// - `erreurDeFlux(erreur)` : classe une erreur de transport du flux (le serveur ne répond pas,
//   `Failed to fetch`) quand l'agent n'a posé aucun état `erreur` ; rend la même forme que
//   `erreurDeEtat` (classe "reseau" pour un serveur injoignable, "inconnue" sinon) ;
// - `erreurAffichee({ etat, flux })` : l'erreur à montrer : celle de l'état si elle existe, sinon
//   celle du flux classée, sinon `null`. Aucune étape intermédiaire « générique » : c'est ce qui
//   supprime le message générique d'une seconde avant le message clair.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Classe =
  | "cle_absente"
  | "cle_refusee"
  | "quota"
  | "fournisseur"
  | "reseau"
  | "validation"
  | "sortie_coupee"
  | "inconnue";
interface ErreurEtat {
  classe: Classe;
  message: string;
  reessayable: boolean;
  remise_a: string | null;
}
interface Affichage {
  phrase: string;
  detail: string;
  reessayer: boolean;
  lienCles: boolean;
}
interface ModuleErreurs {
  CLASSES_ERREUR: readonly Classe[];
  affichageErreur: (erreur: ErreurEtat) => Affichage;
  erreurDeEtat: (valeurs: unknown) => ErreurEtat | null;
  erreurDeFlux: (erreur: unknown) => ErreurEtat;
  erreurAffichee: (sources: { etat: unknown; flux: unknown }) => ErreurEtat | null;
}

const CHEMIN = "./erreurs";

async function charger(): Promise<ModuleErreurs> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleErreurs;
}

const REESSAYER: Record<Classe, boolean> = {
  cle_absente: false,
  cle_refusee: false,
  quota: true,
  fournisseur: true,
  reseau: true,
  validation: false,
  sortie_coupee: false,
  inconnue: true,
};
const CLASSES = Object.keys(REESSAYER) as Classe[];
const INTERDITS = [".env", "langgraph dev", "config.py"];

const erreur = (classe: Classe, surcharge: Partial<ErreurEtat> = {}): ErreurEtat => ({
  classe,
  message: "Message du fournisseur.",
  reessayable: REESSAYER[classe],
  remise_a: null,
  ...surcharge,
});

describe("CLASSES_ERREUR", () => {
  // Bug attrapé : une classe du tableau n'est pas connue de l'interface (phrase manquante).
  it("liste les huit classes du tableau de la spec", async () => {
    const { CLASSES_ERREUR } = await charger();

    expect([...CLASSES_ERREUR].sort()).toEqual([...CLASSES].sort());
  });
});

describe("affichageErreur", () => {
  // Bug attrapé : une classe sans phrase affiche une chaîne vide (une alerte muette).
  it.each(CLASSES)("donne une phrase pour la classe %s", async (classe) => {
    const { affichageErreur } = await charger();

    expect(affichageErreur(erreur(classe)).phrase.trim()).not.toBe("");
  });

  // Bug attrapé : deux classes partagent la même phrase (l'utilisateur ne sait plus quoi faire).
  it("donne une phrase différente à chaque classe", async () => {
    const { affichageErreur } = await charger();

    const phrases = CLASSES.map((classe) => affichageErreur(erreur(classe)).phrase);

    expect(new Set(phrases).size).toBe(CLASSES.length);
  });

  // Bug attrapé : « Réessayer » proposé pour une clé absente (il échoue pareil) ou absent pour
  // un quota.
  it.each(CLASSES)("propose « Réessayer » selon le tableau pour la classe %s", async (classe) => {
    const { affichageErreur } = await charger();

    expect(affichageErreur(erreur(classe)).reessayer).toBe(REESSAYER[classe]);
  });

  // Bug attrapé : le bouton suit un champ `reessayable` faux de l'état au lieu du tableau.
  it("décide du bouton par la classe, pas par le champ reessayable", async () => {
    const { affichageErreur } = await charger();

    expect(affichageErreur(erreur("quota", { reessayable: false })).reessayer).toBe(true);
    expect(affichageErreur(erreur("validation", { reessayable: true })).reessayer).toBe(false);
  });

  // Bug attrapé : l'exemple de la spec, « Quota atteint », est remplacé par un message générique.
  it("dit « Quota atteint » pour un quota", async () => {
    const { affichageErreur } = await charger();

    expect(affichageErreur(erreur("quota")).phrase).toContain("Quota atteint");
  });

  // Bug attrapé : la phrase de clé absente ne renvoie pas aux Paramètres, ou ne donne pas le lien.
  // Spec 72 : les clés de modèle vivent dans la rubrique Fournisseurs.
  it("renvoie la clé absente aux Paramètres, Fournisseurs, avec le lien direct", async () => {
    const { affichageErreur } = await charger();

    const affichage = affichageErreur(
      erreur("cle_absente", { message: "OPENROUTER_API_KEY manque." }),
    );

    expect(affichage.phrase).toContain("Clé de modèle absente : voir Paramètres, Fournisseurs");
    expect(affichage.lienCles).toBe(true);
  });

  // Bug attrapé : un lien vers les clés pour une panne qui n'a rien à voir.
  it("ne propose le lien vers les clés que pour une clé absente", async () => {
    const { affichageErreur } = await charger();

    for (const classe of CLASSES.filter((c) => c !== "cle_absente")) {
      expect(affichageErreur(erreur(classe)).lienCles).toBe(false);
    }
  });

  // Bug attrapé : le message du fournisseur, déjà nettoyé par l'agent, est perdu à l'affichage.
  it("garde le message de l'agent comme détail", async () => {
    const { affichageErreur } = await charger();

    expect(
      affichageErreur(erreur("validation", { message: "Contexte trop long (200 000 tokens)." }))
        .detail,
    ).toBe("Contexte trop long (200 000 tokens).");
  });

  // Bug attrapé : un texte d'interface renvoie à un fichier ou une commande de développeur.
  it.each(CLASSES)("n'écrit ni .env, ni langgraph dev, ni config.py (%s)", async (classe) => {
    const { affichageErreur } = await charger();

    const { phrase } = affichageErreur(erreur(classe));

    for (const mot of INTERDITS) expect(phrase).not.toContain(mot);
  });

  // Bug attrapé : un texte vouvoie l'utilisateur (le tutoiement est partout).
  it.each(CLASSES)("tutoie : pas de « vous », « votre » ni « vérifiez » (%s)", async (classe) => {
    const { affichageErreur } = await charger();

    const { phrase } = affichageErreur(erreur(classe));

    expect(phrase).not.toMatch(/\b(vous|votre|vos|vérifiez|réessayez)\b/i);
  });
});

describe("erreurDeEtat", () => {
  // Bug attrapé : l'erreur de l'état n'est pas lue (l'interface reste sur un message générique).
  it("lit l'erreur posée dans l'état du fil", async () => {
    const { erreurDeEtat } = await charger();
    const posee = erreur("quota", { remise_a: "2026-12-06T10:00:00+00:00" });

    expect(erreurDeEtat({ messages: [], erreur: posee })).toEqual(posee);
  });

  // Bug attrapé : un fil sans erreur (clé absente ou nulle) affiche une alerte vide.
  it("rend null sans erreur dans l'état", async () => {
    const { erreurDeEtat } = await charger();

    expect(erreurDeEtat({ messages: [] })).toBeNull();
    expect(erreurDeEtat({ messages: [], erreur: null })).toBeNull();
    expect(erreurDeEtat(undefined)).toBeNull();
    expect(erreurDeEtat(null)).toBeNull();
  });

  // Bug attrapé : une forme illisible (vieille version de l'agent) fait lever le rendu.
  it("rend null pour une forme illisible ou une classe inconnue", async () => {
    const { erreurDeEtat } = await charger();

    expect(erreurDeEtat({ erreur: "boum" })).toBeNull();
    expect(erreurDeEtat({ erreur: { classe: "inventee", message: "x" } })).toBeNull();
    expect(erreurDeEtat({ erreur: { message: "x" } })).toBeNull();
  });
});

describe("erreurDeFlux", () => {
  // Bug attrapé : un serveur arrêté est présenté comme un problème de clé ou de modèle.
  it("classe un serveur injoignable en « reseau », réessayable", async () => {
    const { erreurDeFlux } = await charger();

    const classee = erreurDeFlux(new TypeError("Failed to fetch"));

    expect(classee.classe).toBe("reseau");
    expect(classee.reessayable).toBe(true);
  });

  // Bug attrapé : une erreur de flux quelconque lève, ou disparaît.
  it("classe le reste en « inconnue », sans lever", async () => {
    const { erreurDeFlux } = await charger();

    expect(erreurDeFlux(new Error("autre chose")).classe).toBe("inconnue");
    expect(erreurDeFlux("texte").classe).toBe("inconnue");
    expect(erreurDeFlux(undefined).classe).toBe("inconnue");
  });

  // Bug attrapé : le message du flux ressort avec `langgraph dev` ou `.env` (texte du constat
  // du 2026-12-05 : « Vérifie que `langgraph dev` tourne… »).
  it("n'écrit ni .env, ni langgraph dev, ni config.py dans son message", async () => {
    const { erreurDeFlux, affichageErreur } = await charger();

    for (const source of [new TypeError("Failed to fetch"), new Error("x")]) {
      const { phrase, detail } = affichageErreur(erreurDeFlux(source));
      for (const mot of INTERDITS) {
        expect(phrase).not.toContain(mot);
        expect(detail).not.toContain(mot);
      }
    }
  });
});

describe("erreurAffichee", () => {
  // Bug attrapé : constat du 2026-12-05, un message générique (erreur du flux) s'affiche environ
  // une seconde avant le message clair de l'état.
  it("préfère l'erreur de l'état à celle du flux, sans étape générique", async () => {
    const { erreurAffichee } = await charger();
    const posee = erreur("cle_absente");

    expect(erreurAffichee({ etat: { erreur: posee }, flux: new Error("500") })).toEqual(posee);
  });

  // Bug attrapé : une erreur de transport sans état `erreur` n'affiche rien (alerte muette).
  it("retombe sur l'erreur du flux, classée, quand l'état n'en porte pas", async () => {
    const { erreurAffichee } = await charger();

    const affichee = erreurAffichee({
      etat: { messages: [] },
      flux: new TypeError("Failed to fetch"),
    });

    expect(affichee?.classe).toBe("reseau");
  });

  // Bug attrapé : une alerte s'affiche alors que tout va bien.
  it("rend null sans erreur ni dans l'état ni dans le flux", async () => {
    const { erreurAffichee } = await charger();

    expect(erreurAffichee({ etat: { messages: [] }, flux: null })).toBeNull();
    expect(erreurAffichee({ etat: undefined, flux: undefined })).toBeNull();
  });
});

describe("messageEchecAssistant (texte existant, spec 09 : sans `.env`)", () => {
  const cles = (openrouter: boolean, deepseek: boolean) => [
    { nom: "OPENROUTER_API_KEY", role: "modèle", presente: openrouter },
    { nom: "DEEPSEEK_API_KEY", role: "modèle", presente: deepseek },
  ];

  // Bug attrapé : le message de clé absente d'un assistant renvoie à un fichier `.env` que
  // l'utilisateur de l'interface n'a pas à connaître.
  it("n'écrit ni .env, ni langgraph dev, ni config.py quand une clé manque", () => {
    const message = messageEchecAssistant(cles(false, true), new Error("401"));

    expect(message).toContain("OPENROUTER_API_KEY");
    for (const mot of INTERDITS) expect(message).not.toContain(mot);
  });

  // Bug attrapé : le message de panne sans clé manquante garde un mot interdit.
  it("n'écrit ni .env, ni langgraph dev, ni config.py quand les clés sont posées", () => {
    const message = messageEchecAssistant(cles(true, true), new Error("délai"));

    for (const mot of INTERDITS) expect(message).not.toContain(mot);
  });
});
