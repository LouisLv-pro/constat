import { describe, expect, it } from "vitest";
import { filtrerDocuments, insererMention, motEnCours } from "./mentions";

// Spec 17, saisie du message : taper `@` ouvre la liste des documents du projet, filtrée par la
// suite tapée (titre ou id, sans casse ni accent) ; choisir un document insère `@id` à la place
// du mot en cours. Fonctions pures, sans React :
// - `motEnCours(texte, curseur)` : la suite tapée après `@` si le curseur termine un mot qui
//   commence par `@`, sinon `null` ;
// - `filtrerDocuments(documents, suite)` : les documents dont le titre ou l'id contient la suite ;
// - `insererMention(texte, curseur, id)` : `{ texte, curseur }`, curseur juste après `@id`.

const DOCUMENTS = [
  { id: "bilan-2025", titre: "Bilan 2025" },
  { id: "etude-marche", titre: "Étude de marché" },
  { id: "objectifs", titre: "Cibles de l'année" },
  { id: "charte", titre: "Charte graphique" },
];

function ids(documents: { id: string }[]): string[] {
  return documents.map((d) => d.id);
}

describe("motEnCours", () => {
  // Bug attrapé : la liste ne s'ouvre pas sur un `@` seul, avant toute lettre.
  it("rend une suite vide juste après un @", () => {
    expect(motEnCours("Résume @", 8)).toBe("");
  });

  // Bug attrapé : la suite lue jusqu'à la fin du texte plutôt que jusqu'au curseur.
  it("rend la suite tapée entre le @ et le curseur", () => {
    const texte = "Résume @bil et compare";
    expect(motEnCours(texte, "Résume @bil".length)).toBe("bil");
  });

  // Bug attrapé : la liste s'ouvre au milieu d'une adresse électronique.
  it("ne rend rien pour un @ collé à un mot", () => {
    const texte = "Écris à marie@exemple";
    expect(motEnCours(texte, texte.length)).toBeNull();
  });

  // Bug attrapé : la liste reste ouverte une fois le mot fini par une espace.
  it("ne rend rien quand le curseur est après une espace", () => {
    const texte = "Résume @bilan ";
    expect(motEnCours(texte, texte.length)).toBeNull();
  });
});

describe("filtrerDocuments", () => {
  // Bug attrapé : une suite vide qui vide la liste au lieu de tout proposer.
  it("rend tous les documents pour une suite vide", () => {
    expect(ids(filtrerDocuments(DOCUMENTS, ""))).toEqual(ids(DOCUMENTS));
  });

  // Bug attrapé : un filtre sensible à la casse (« BIL » ne trouve pas « Bilan »).
  it("filtre par titre sans tenir compte de la casse", () => {
    expect(ids(filtrerDocuments(DOCUMENTS, "BIL"))).toEqual(["bilan-2025"]);
  });

  // Bug attrapé : un filtre sensible aux accents (« etude » ne trouve pas « Étude »).
  it("filtre par titre sans tenir compte des accents", () => {
    expect(ids(filtrerDocuments(DOCUMENTS, "etude de"))).toEqual(["etude-marche"]);
    expect(ids(filtrerDocuments(DOCUMENTS, "marche"))).toEqual(["etude-marche"]);
  });

  // Bug attrapé : un filtre sur le seul titre, l'id tapé tel qu'affiché ne trouve rien.
  it("filtre aussi par id", () => {
    expect(ids(filtrerDocuments(DOCUMENTS, "obj"))).toEqual(["objectifs"]);
  });

  // Bug attrapé : un filtre qui laisse passer tout document quand rien ne correspond.
  it("ne rend rien quand aucun titre ni id ne correspond", () => {
    expect(filtrerDocuments(DOCUMENTS, "zzz")).toEqual([]);
  });
});

describe("insererMention", () => {
  // Bug attrapé : `@id` ajouté après la suite tapée (« @bil@bilan-2025 ») au lieu de la remplacer.
  it("remplace le mot en cours par @id à la fin du texte", () => {
    const texte = "Résume @bil";

    expect(insererMention(texte, texte.length, "bilan-2025")).toEqual({
      texte: "Résume @bilan-2025",
      curseur: "Résume @bilan-2025".length,
    });
  });

  // Bug attrapé : le texte après le curseur perdu ou décalé lors de l'insertion.
  it("remplace le mot en cours au milieu du texte et garde la suite", () => {
    const texte = "Résume @bil et compare";

    expect(insererMention(texte, "Résume @bil".length, "bilan-2025")).toEqual({
      texte: "Résume @bilan-2025 et compare",
      curseur: "Résume @bilan-2025".length,
    });
  });

  // Bug attrapé : un `@` seul (liste ouverte, rien tapé) qui n'est pas remplacé.
  it("remplace un @ seul", () => {
    expect(insererMention("Lis @", 5, "charte")).toEqual({
      texte: "Lis @charte",
      curseur: "Lis @charte".length,
    });
  });
});
