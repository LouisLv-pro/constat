// Spec 107 : un message entre dans la file avant la fin du dépôt de ses pièces, et l'attend.
import { describe, expect, it } from "vitest";
import {
  aiguillerEnvoi,
  finirDepot,
  prochainEnvoi,
  sansVides,
  textesEcrits,
  type EntreeFile,
} from "./file";
import { ajouterPuces, texteDesPuces, type PieceJointe } from "./pieces";

const LIBRE = { tourEnCours: false, validationEnAttente: false, erreur: false, arrete: false };
const puces = (...noms: string[]) => {
  let cle = 0;
  const fichiers = noms.map((nom) => new File(["x,y\n1,2\n"], nom));
  return ajouterPuces([], fichiers, () => ++cle).puces;
};
const source = (nom: string): PieceJointe => ({ nature: "source", id: nom.split(".")[0]!, nom });
const enDepot = (id: string, texte: string, ...noms: string[]): EntreeFile => ({
  id,
  texte,
  pieces: [],
  puces: puces(...noms),
});
const suivante: EntreeFile = { id: "b", texte: "Puis ceci", pieces: [] };

describe("message en file avec ses pièces en dépôt", () => {
  // Bug attrapé : le message part sans ses pièces dès que le tour finit.
  it("attend la fin de son dépôt, et retient les suivants", () => {
    const file = [enDepot("a", "Les stocks", "stocks.csv"), suivante];
    expect(prochainEnvoi(file, LIBRE)).toBeNull();

    const pret = finirDepot(file, "a", [source("stocks.csv")]);
    expect(prochainEnvoi(pret, LIBRE)).toEqual({
      message: { id: "a", texte: "Les stocks", pieces: [source("stocks.csv")] },
      file: [suivante],
    });
  });

  // Bug attrapé : tour fini, dépôt en cours, un nouveau message passe devant.
  it("un message envoyé derrière lui, même entre deux tours, prend la suite", () => {
    const file = [enDepot("a", "Les stocks", "stocks.csv")];
    const sortie = aiguillerEnvoi({ tourEnCours: false, file }, "Puis ceci", [], "b");
    expect(sortie).toEqual({ action: "mettre-en-file", file: [...file, suivante] });
  });

  // Bug attrapé : « Fichiers joints : bon.csv, vide.csv » part alors que vide.csv a été retiré.
  it("un texte qui nomme les fichiers suit ceux qui restent ; sans fichier, il disparaît", () => {
    const nom = texteDesPuces(puces("bon.csv", "vide.csv"));
    const file = [enDepot("a", nom, "bon.csv", "vide.csv"), suivante];
    expect(finirDepot(file, "a", [source("bon.csv")])[0]!.texte).toBe("Fichier joint : bon.csv");
    expect(finirDepot(file, "a", [])).toEqual([suivante]);
  });

  // Bug attrapé : la dernière pièce retirée emporte le texte qu'on est en train de taper.
  it("en cours de modification, l'entrée reste ; annulée, elle s'en va", () => {
    const file = [enDepot("a", texteDesPuces(puces("vide.csv")), "vide.csv"), suivante];
    const pendant = finirDepot(file, "a", [], "a");
    expect(pendant.map((e) => e.id)).toEqual(["a", "b"]);
    expect(prochainEnvoi(pendant, { ...LIBRE, enEdition: "a" })).toBeNull();
    expect(sansVides(pendant)).toEqual([suivante]);
  });

  // Bug attrapé : quitter la conversation perd le texte, ou rend « Fichier joint : … ».
  it("les textes écrits se retrouvent, sans ceux qui nomment des fichiers", () => {
    const file: EntreeFile[] = [
      enDepot("a", "Les stocks", "stocks.csv"),
      enDepot("c", texteDesPuces(puces("bon.csv")), "bon.csv"),
      { id: "d", texte: "Fichier joint : note.md", pieces: [source("note.md")] },
      suivante,
    ];
    expect(textesEcrits(file)).toBe("Les stocks\n\nPuis ceci");
    expect(textesEcrits([])).toBe("");
  });

  // Bug attrapé : un texte écrit par l'utilisateur disparaît avec sa dernière pièce.
  it("un texte écrit reste, même sans pièce", () => {
    const file = [enDepot("a", "Les stocks", "vide.csv")];
    expect(finirDepot(file, "a", [])).toEqual([{ id: "a", texte: "Les stocks", pieces: [] }]);
  });
});
