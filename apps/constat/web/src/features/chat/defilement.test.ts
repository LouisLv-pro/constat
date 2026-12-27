import { describe, expect, it } from "vitest";

// Spec 09, « Défilement à trois modes » : machine d'état pure.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/defilement.ts` :
// - `ModeDefilement` : "suivre" | "ancrer" | "libre" ;
// - `modeSuivant(mode, evenement)` ; événements : "envoi" (l'utilisateur envoie), "remonte"
//   (l'utilisateur remonte dans le fil), "aller-en-bas" (clic sur « Aller en bas ») ;
// - `actionAuMorceau(mode)` : ce que la vue fait à chaque morceau reçu : "bas" (rester en bas)
//   ou "rien" ;
// - `actionALEnvoi(mode)` : ce que la vue fait à l'envoi (mode déjà passé par "envoi") :
//   "message-en-haut" ou "rien" ;
// - `boutonAllerEnBas(mode)` : le bouton est-il visible ;
// - `estEnBas({ scrollTop, scrollHeight, clientHeight })` : la vue est-elle en bas ;
// - `aRemonte(avant, apres)` : `scrollTop` a-t-il diminué (geste de l'utilisateur).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Mode = "suivre" | "ancrer" | "libre";
type Evenement = "envoi" | "remonte" | "aller-en-bas";
interface ModuleDefilement {
  modeSuivant: (mode: Mode, evenement: Evenement) => Mode;
  actionAuMorceau: (mode: Mode) => "bas" | "rien";
  actionALEnvoi: (mode: Mode) => "message-en-haut" | "rien";
  boutonAllerEnBas: (mode: Mode) => boolean;
  estEnBas: (mesure: { scrollTop: number; scrollHeight: number; clientHeight: number }) => boolean;
  aRemonte: (avant: number, apres: number) => boolean;
}

const CHEMIN = "./defilement";

async function charger(): Promise<ModuleDefilement> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleDefilement;
}

const MODES: Mode[] = ["suivre", "ancrer", "libre"];

describe("modeSuivant", () => {
  // Bug attrapé : l'envoi d'un message ne ramène pas à la conversation (mode libre conservé).
  it.each(MODES)("passe en « ancrer » à l'envoi depuis « %s »", async (mode) => {
    const { modeSuivant } = await charger();

    expect(modeSuivant(mode, "envoi")).toBe("ancrer");
  });

  // Bug attrapé : la vue continue de défiler de force alors que l'utilisateur est remonté.
  it.each(MODES)("passe en « libre » dès que l'utilisateur remonte depuis « %s »", async (mode) => {
    const { modeSuivant } = await charger();

    expect(modeSuivant(mode, "remonte")).toBe("libre");
  });

  // Bug attrapé : « Aller en bas » ne rend pas le suivi automatique.
  it("repasse en « suivre » au clic sur « Aller en bas »", async () => {
    const { modeSuivant } = await charger();

    expect(modeSuivant("libre", "aller-en-bas")).toBe("suivre");
  });
});

describe("actionAuMorceau", () => {
  // Bug attrapé : la vue ne reste pas en bas pendant que la réponse se déroule.
  it("suit le bas en mode « suivre »", async () => {
    const { actionAuMorceau } = await charger();

    expect(actionAuMorceau("suivre")).toBe("bas");
  });

  // Bug attrapé : défilement forcé par un morceau alors que l'utilisateur a remonté le fil
  // (règle du front : jamais de défilement forcé).
  it("ne défile pas en mode « libre »", async () => {
    const { actionAuMorceau } = await charger();

    expect(actionAuMorceau("libre")).toBe("rien");
  });

  // Bug attrapé : en mode « ancrer », un morceau repousse le message de l'utilisateur hors de
  // la vue (il devait rester en haut, la réponse se déroule dessous).
  it("ne défile pas en mode « ancrer »", async () => {
    const { actionAuMorceau } = await charger();

    expect(actionAuMorceau("ancrer")).toBe("rien");
  });
});

describe("actionALEnvoi", () => {
  // Bug attrapé : à l'envoi, le message de l'utilisateur ne vient pas en haut de la vue.
  it("place le message de l'utilisateur en haut en mode « ancrer »", async () => {
    const { actionALEnvoi } = await charger();

    expect(actionALEnvoi("ancrer")).toBe("message-en-haut");
  });

  it.each<Mode>(["suivre", "libre"])("ne place rien en mode « %s »", async (mode) => {
    const { actionALEnvoi } = await charger();

    expect(actionALEnvoi(mode)).toBe("rien");
  });
});

describe("boutonAllerEnBas", () => {
  // Bug attrapé : le bouton manque en mode libre, ou gêne quand la vue suit le bas.
  it("n'est visible qu'en mode « libre »", async () => {
    const { boutonAllerEnBas } = await charger();

    expect(boutonAllerEnBas("libre")).toBe(true);
    expect(boutonAllerEnBas("suivre")).toBe(false);
    expect(boutonAllerEnBas("ancrer")).toBe(false);
  });
});

describe("estEnBas et aRemonte", () => {
  // Bug attrapé : la vue en bas est prise pour une vue remontée (le suivi ne reprend jamais).
  it("reconnaît la vue en bas, et une vue loin du bas", async () => {
    const { estEnBas } = await charger();

    expect(estEnBas({ scrollTop: 600, scrollHeight: 1000, clientHeight: 400 })).toBe(true);
    expect(estEnBas({ scrollTop: 100, scrollHeight: 1000, clientHeight: 400 })).toBe(false);
  });

  // Bug attrapé : une conversation plus courte que la vue (rien à défiler) est dite « remontée ».
  it("tient pour en bas une conversation qui tient dans la vue", async () => {
    const { estEnBas } = await charger();

    expect(estEnBas({ scrollTop: 0, scrollHeight: 300, clientHeight: 400 })).toBe(true);
  });

  // Bug attrapé : l'arrivée d'un morceau (la hauteur grandit, `scrollTop` ne bouge pas) est prise
  // pour un geste de l'utilisateur.
  it("ne voit un geste vers le haut que si scrollTop diminue", async () => {
    const { aRemonte } = await charger();

    expect(aRemonte(500, 420)).toBe(true);
    expect(aRemonte(500, 500)).toBe(false);
    expect(aRemonte(500, 640)).toBe(false);
  });
});
