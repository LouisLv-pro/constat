import { describe, expect, it } from "vitest";

// Spec 46, « Modifier un message et relancer » : logique pure de la saisie en mode modification.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/editionMessage.ts` :
// - `peutModifierMessage(etat)` avec `etat = { tourEnCours, validationEnAttente, filArchive }` :
//   vrai uniquement quand les trois drapeaux sont faux ;
// - `demarrerModification(message, etat, brouillonActuel)` :
//   `message = { id, role, texte }` (`role: "user" | "assistant" | "tool"`). Rend `null` si
//   `!peutModifierMessage(etat)` ou si `message.role !== "user"`. Sinon rend :
//   `{ messageId, texteInitial, texteSaisie, brouillonPrecedent, bandeau, nonDefait }`, où
//   `texteSaisie` reprend `message.texte`, `bandeau` contient « Tu modifies un message : ce qui
//   suit sera remplacé. », et `nonDefait` précise ce qui n'est pas défait (analyses, supports,
//   mémoire/note) ;
// - `annulerModification(edition)` : rend `{ edition: null, texteSaisie: edition.brouillonPrecedent }` ;
// - `validerModification(edition, nouveauTexte)` : rend `{ messageId, texte }` si le texte n'est
//   pas vide (hors espaces), sinon `null`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface EtatEdition {
  tourEnCours: boolean;
  validationEnAttente: boolean;
  filArchive: boolean;
}

interface MessageEditable {
  id: string;
  role: "user" | "assistant" | "tool";
  texte: string;
}

interface EditionEnCours {
  messageId: string;
  texteInitial: string;
  texteSaisie: string;
  brouillonPrecedent: string;
  bandeau: string;
  nonDefait: string;
}

interface ModuleEdition {
  peutModifierMessage: (etat: EtatEdition) => boolean;
  demarrerModification: (
    message: MessageEditable,
    etat: EtatEdition,
    brouillonActuel?: string,
  ) => EditionEnCours | null;
  annulerModification: (edition: EditionEnCours) => { edition: null; texteSaisie: string };
  validerModification: (
    edition: EditionEnCours,
    nouveauTexte: string,
  ) => { messageId: string; texte: string } | null;
}

const CHEMIN = "./editionMessage";

async function charger(): Promise<ModuleEdition> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleEdition;
}

const disponible: EtatEdition = {
  tourEnCours: false,
  validationEnAttente: false,
  filArchive: false,
};

const messageUtilisateur: MessageEditable = {
  id: "msg-2",
  role: "user",
  texte: "Compare la marge par ville au T3",
};

describe("peutModifierMessage", () => {
  // Bug attrapé : le bouton « Modifier » reste actif pendant un tour, une validation en attente ou
  // sur un fil archivé, ce qui corrompt l'état du fil.
  it("est disponible uniquement hors tour, hors validation et sur un fil non archivé", async () => {
    const { peutModifierMessage } = await charger();

    expect(peutModifierMessage(disponible)).toBe(true);
    expect(peutModifierMessage({ ...disponible, tourEnCours: true })).toBe(false);
    expect(peutModifierMessage({ ...disponible, validationEnAttente: true })).toBe(false);
    expect(peutModifierMessage({ ...disponible, filArchive: true })).toBe(false);
  });
});

describe("demarrerModification", () => {
  // Bug attrapé : « Modifier » vide la saisie ou oublie d'avertir sur ce qui n'est pas défait
  // (analyses, supports sur disque, notes approuvées en mémoire).
  it("remet le texte du message dans la saisie et affiche le bandeau avec ce qui n'est pas défait", async () => {
    const { demarrerModification } = await charger();

    const edition = demarrerModification(messageUtilisateur, disponible, "brouillon en cours");

    expect(edition).not.toBeNull();
    expect(edition?.messageId).toBe("msg-2");
    expect(edition?.texteInitial).toBe(messageUtilisateur.texte);
    expect(edition?.texteSaisie).toBe(messageUtilisateur.texte);
    expect(edition?.brouillonPrecedent).toBe("brouillon en cours");
    expect(edition?.bandeau).toContain("Tu modifies un message : ce qui suit sera remplacé.");
    expect(edition?.nonDefait.toLowerCase()).toMatch(/analyse/);
    expect(edition?.nonDefait.toLowerCase()).toMatch(/support/);
    expect(edition?.nonDefait.toLowerCase()).toMatch(/m[ée]moire|note/);
  });

  // Bug attrapé : « Modifier » démarre quand même pendant un tour, une validation ou sur un fil archivé.
  it("refuse (rend null) quand la modification est indisponible", async () => {
    const { demarrerModification } = await charger();

    expect(
      demarrerModification(messageUtilisateur, { ...disponible, tourEnCours: true }),
    ).toBeNull();
    expect(
      demarrerModification(messageUtilisateur, { ...disponible, validationEnAttente: true }),
    ).toBeNull();
    expect(
      demarrerModification(messageUtilisateur, { ...disponible, filArchive: true }),
    ).toBeNull();
  });

  // Bug attrapé : un message de l'assistant ou d'un outil peut être ouvert en modification.
  it("refuse un message qui n'est pas de l'utilisateur", async () => {
    const { demarrerModification } = await charger();

    expect(
      demarrerModification({ id: "m-ai", role: "assistant", texte: "Réponse" }, disponible),
    ).toBeNull();
    expect(
      demarrerModification({ id: "m-tool", role: "tool", texte: "SQL" }, disponible),
    ).toBeNull();
  });
});

describe("annulerModification et validerModification", () => {
  // Bug attrapé : « Annuler » efface le brouillon que l'utilisateur avait tapé avant de cliquer Modifier.
  it("Annuler quitte le mode modification et restaure le brouillon précédent", async () => {
    const { demarrerModification, annulerModification } = await charger();
    const edition = demarrerModification(messageUtilisateur, disponible, "Question en préparation");
    expect(edition).not.toBeNull();

    expect(annulerModification(edition!)).toEqual({
      edition: null,
      texteSaisie: "Question en préparation",
    });
  });

  // Bug attrapé : envoyer un message modifié vide relance un tour vide, ou perd l'identifiant du message.
  it("valide le nouveau texte non vide et refuse un texte vide ou d'espaces", async () => {
    const { demarrerModification, validerModification } = await charger();
    const edition = demarrerModification(messageUtilisateur, disponible, "");
    expect(edition).not.toBeNull();

    expect(validerModification(edition!, "Compare la marge par région au T3")).toEqual({
      messageId: "msg-2",
      texte: "Compare la marge par région au T3",
    });
    expect(validerModification(edition!, "")).toBeNull();
    expect(validerModification(edition!, "   \n  ")).toBeNull();
  });
});
