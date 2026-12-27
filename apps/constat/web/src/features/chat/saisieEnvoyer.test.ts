import { describe, expect, it } from "vitest";

// Spec 61, « Zone de saisie » : le bouton « Envoyer » devient un bouton rond à icône, avec le nom
// accessible « Envoyer ». Il garde ses règles (spec 09) : inactif si le champ est vide ou la
// saisie bloquée, actif pendant un tour (file de messages).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/saisie.ts` :
// - `boutonEnvoyer({valeur, saisieBloquee, tourEnCours})` rend `{nomAccessible, actif}`.
// Entrée et Maj+Entrée (inchangés) sont déjà couverts par `saisie.test.ts` (`actionTouche`).
// Chargé à l'exécution : tant que la fonction manque, chaque test échoue, pas la compilation.

interface EtatBouton {
  valeur: string;
  saisieBloquee: boolean;
  tourEnCours: boolean;
}

interface ModuleSaisie {
  boutonEnvoyer: (etat: EtatBouton) => { nomAccessible: string; actif: boolean };
}

const CHEMIN = "./saisie";

async function charger(): Promise<ModuleSaisie> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleSaisie>;
  expect(typeof module.boutonEnvoyer).toBe("function");
  return module as ModuleSaisie;
}

const etat = (surcharge: Partial<EtatBouton> = {}): EtatBouton => ({
  valeur: "CA par ville ?",
  saisieBloquee: false,
  tourEnCours: false,
  ...surcharge,
});

describe("bouton « Envoyer »", () => {
  // Bug attrapé : le bouton réduit à son icône perd son nom pour un lecteur d'écran (ou prend
  // celui de l'icône, « flèche vers le haut »).
  it("a le nom accessible « Envoyer »", async () => {
    const { boutonEnvoyer } = await charger();

    expect(boutonEnvoyer(etat()).nomAccessible).toBe("Envoyer");
    expect(boutonEnvoyer(etat({ valeur: "" })).nomAccessible).toBe("Envoyer");
  });

  // Bug attrapé : un message vide, ou fait d'espaces et de retours à la ligne, peut partir.
  it("est inactif quand le champ est vide ou ne contient que des blancs", async () => {
    const { boutonEnvoyer } = await charger();

    expect(boutonEnvoyer(etat({ valeur: "" })).actif).toBe(false);
    expect(boutonEnvoyer(etat({ valeur: "  \n\t " })).actif).toBe(false);
  });

  // Bug attrapé : on envoie un message pendant qu'une validation attend sa réponse.
  it("est inactif quand la saisie est bloquée", async () => {
    const { boutonEnvoyer } = await charger();

    expect(boutonEnvoyer(etat({ saisieBloquee: true })).actif).toBe(false);
  });

  // Bug attrapé : la refonte désactive « Envoyer » pendant un tour : la file de messages de la
  // spec 09 n'est plus joignable.
  it("reste actif pendant un tour quand le champ est rempli", async () => {
    const { boutonEnvoyer } = await charger();

    expect(boutonEnvoyer(etat()).actif).toBe(true);
    expect(boutonEnvoyer(etat({ tourEnCours: true })).actif).toBe(true);
  });
});
