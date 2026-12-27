import { describe, expect, it } from "vitest";
import { cleBrouillon, deplacerBrouillon, lireEtat, lireBrouillon } from "@/lib/etatInterface";
import { aiguillerEnvoi, prochainEnvoi, type EntreeFile } from "./file";

const libre = { tourEnCours: false, validationEnAttente: false, erreur: false, arrete: false };
const file: EntreeFile[] = [
  { id: "a", texte: "alpha", pieces: [] },
  { id: "b", texte: "beta", pieces: [] },
];

describe("message de la file en cours de modification", () => {
  // Bug attrapé : le message part sans sa correction, puis la correction écrase le suivant.
  it("retient la file tant que son tour est venu et qu'il est ouvert", () => {
    expect(prochainEnvoi(file, { ...libre, enEdition: "a" })).toBeNull();
    expect(prochainEnvoi(file, { ...libre, enEdition: null })?.message.texte).toBe("alpha");
  });

  // Bug attrapé : modifier le dernier message bloque toute la file.
  it("laisse partir ceux qui le précèdent", () => {
    expect(prochainEnvoi(file, { ...libre, enEdition: "b" })?.message.texte).toBe("alpha");
  });

  it("chaque message mis en file garde l'id reçu", () => {
    const sortie = aiguillerEnvoi({ tourEnCours: true, file }, "gamma", [], "c");
    expect(sortie.action === "mettre-en-file" && sortie.file.map((e) => e.id)).toEqual([
      "a",
      "b",
      "c",
    ]);
  });
});

describe("brouillon d'un fil qui vient de naître", () => {
  // Bug attrapé : le brouillon reste sous la clé du projet et ressort dans « Nouvelle conversation ».
  it("quitte la clé du projet pour celle du fil", () => {
    const vide = lireEtat({
      length: 0,
      key: () => null,
      getItem: () => null,
      setItem: () => {},
      removeItem: () => {},
    });
    const neuve = cleBrouillon({ threadId: null, projet: "ventes" });
    const fil = cleBrouillon({ threadId: "f1", projet: "ventes" });
    const etat = deplacerBrouillon({ ...vide, brouillons: { [neuve]: "la suite" } }, neuve, fil);
    expect(lireBrouillon(etat, fil)).toBe("la suite");
    expect(lireBrouillon(etat, neuve)).toBe("");
  });
});
