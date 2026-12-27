import { describe, expect, it, vi } from "vitest";

// Spec 32 (interface) : sous une réponse de l'assistant et dans l'en-tête d'un support, un pouce
// haut et un pouce bas. Le pouce bas demande le motif ; rien n'est envoyé sans lui.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/avis.ts` :
// - `MAX_MOTIF` : 300, la limite de la spec ;
// - `creerAvis(envoyer)` : `{ choisir(avis), motifOuvert(), saisir(motif), valider(), annuler() }` ;
//   `envoyer({ avis, motif })` est appelé au plus une fois par avis ;
// - `choisir("haut")` envoie tout de suite, avec un motif vide ; `choisir("bas")` n'envoie rien et
//   ouvre le motif ;
// - `valider()` ne fait rien et rend `false` sans motif (vide ou fait d'espaces) ou au-dessus de
//   `MAX_MOTIF` ; sinon elle envoie `{ avis: "bas", motif }` (motif rogné), ferme le motif et rend
//   `true` ;
// - `annuler()` ferme le motif sans rien envoyer.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type Avis = "haut" | "bas";

interface AvisEnvoye {
  avis: Avis;
  motif: string;
}

interface SaisieAvis {
  choisir: (avis: Avis) => void | Promise<void>;
  motifOuvert: () => boolean;
  saisir: (motif: string) => void;
  valider: () => Promise<boolean>;
  annuler: () => void;
}

interface ModuleAvis {
  MAX_MOTIF: number;
  creerAvis: (envoyer: (avis: AvisEnvoye) => unknown) => SaisieAvis;
}

const CHEMIN = "./avis";

async function charger(): Promise<ModuleAvis> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleAvis>;
  return module as ModuleAvis;
}

describe("creerAvis", () => {
  it("fixe la limite du motif à 300 caractères", async () => {
    // Bug attrapé : une limite différente de celle que le code impose côté agent.
    const { MAX_MOTIF } = await charger();

    expect(MAX_MOTIF).toBe(300);
  });

  it("envoie le pouce haut tout de suite, avec un motif vide", async () => {
    // Bug attrapé : le pouce haut ouvre aussi le motif (un clic de plus pour un geste simple).
    const { creerAvis } = await charger();
    const envoyer = vi.fn();
    const saisie = creerAvis(envoyer);

    await saisie.choisir("haut");

    expect(envoyer).toHaveBeenCalledTimes(1);
    expect(envoyer).toHaveBeenCalledWith({ avis: "haut", motif: "" });
    expect(saisie.motifOuvert()).toBe(false);
  });

  it("ouvre le motif au pouce bas et n'envoie rien", async () => {
    // Bug attrapé : le pouce bas part sans motif dès le clic.
    const { creerAvis } = await charger();
    const envoyer = vi.fn();
    const saisie = creerAvis(envoyer);

    await saisie.choisir("bas");

    expect(saisie.motifOuvert()).toBe(true);
    expect(envoyer).not.toHaveBeenCalled();
  });

  it("n'envoie rien tant que le motif est vide ou fait d'espaces", async () => {
    // Bug attrapé : un pouce bas validé sans motif (la spec l'exige).
    const { creerAvis } = await charger();
    const envoyer = vi.fn();
    const saisie = creerAvis(envoyer);
    await saisie.choisir("bas");

    expect(await saisie.valider()).toBe(false);
    saisie.saisir("   ");
    expect(await saisie.valider()).toBe(false);

    expect(envoyer).not.toHaveBeenCalled();
    expect(saisie.motifOuvert()).toBe(true);
  });

  it("envoie le pouce bas avec son motif rogné puis ferme le motif", async () => {
    // Bug attrapé : motif perdu, non rogné, ou motif laissé ouvert après l'envoi.
    const { creerAvis } = await charger();
    const envoyer = vi.fn();
    const saisie = creerAvis(envoyer);
    await saisie.choisir("bas");
    saisie.saisir("  Le total est faux  ");

    expect(await saisie.valider()).toBe(true);

    expect(envoyer).toHaveBeenCalledTimes(1);
    expect(envoyer).toHaveBeenCalledWith({ avis: "bas", motif: "Le total est faux" });
    expect(saisie.motifOuvert()).toBe(false);
  });

  it("accepte un motif de 300 caractères et refuse un de 301", async () => {
    // Bug attrapé : borne exclusive, ou limite absente côté interface (le refus viendrait trop
    // tard, de l'agent).
    const { creerAvis, MAX_MOTIF } = await charger();
    const envoyer = vi.fn();
    const saisie = creerAvis(envoyer);
    await saisie.choisir("bas");

    saisie.saisir("é".repeat(MAX_MOTIF + 1));
    expect(await saisie.valider()).toBe(false);
    expect(envoyer).not.toHaveBeenCalled();

    saisie.saisir("é".repeat(MAX_MOTIF));
    expect(await saisie.valider()).toBe(true);
    expect(envoyer).toHaveBeenCalledTimes(1);
  });

  it("n'envoie rien quand on annule le motif", async () => {
    // Bug attrapé : « Annuler » envoie quand même l'avis.
    const { creerAvis } = await charger();
    const envoyer = vi.fn();
    const saisie = creerAvis(envoyer);
    await saisie.choisir("bas");
    saisie.saisir("Pas clair");

    saisie.annuler();

    expect(envoyer).not.toHaveBeenCalled();
    expect(saisie.motifOuvert()).toBe(false);
  });

  it("n'envoie pas deux fois le même avis sur un double clic de validation", async () => {
    // Bug attrapé : deux lignes de journal pour un seul avis.
    const { creerAvis } = await charger();
    const envoyer = vi.fn();
    const saisie = creerAvis(envoyer);
    await saisie.choisir("bas");
    saisie.saisir("Faux");

    await saisie.valider();
    const second = await saisie.valider();

    expect(second).toBe(false);
    expect(envoyer).toHaveBeenCalledTimes(1);
  });
});
