import { describe, expect, it } from "vitest";
import { filtrerSkills, insererCommande, requeteCommande } from "./commandes";

// Spec 18, interface : taper `/` au début du message ouvre la liste des skills actifs (nom,
// description), filtrée par la suite tapée ; choisir insère `/nom `.
// `requeteCommande(texte)` : la suite tapée après le `/` de tête, ou `null` si la liste ne doit
// pas s'ouvrir. `filtrerSkills(skills, requete)` : les skills dont le nom commence par la suite.
// `insererCommande(texte, nom)` : le texte de la saisie après le choix.

const SKILLS = [
  { nom: "bilan", description: "Bilan périodique d'une mesure" },
  { nom: "comparer", description: "Comparaison de segments" },
  { nom: "ecarts", description: "Hausses et chutes à expliquer" },
  { nom: "synthese", description: "Support court pour décideur" },
];

describe("requeteCommande", () => {
  // Bug attrapé : la liste ne s'ouvre pas sur le `/` seul, premier caractère tapé.
  it("s'ouvre sur un `/` seul en début de message, avec une suite vide", () => {
    expect(requeteCommande("/")).toBe("");
  });

  // Bug attrapé : la suite tapée n'est pas transmise au filtre.
  it("rend la suite tapée après le `/` de tête", () => {
    expect(requeteCommande("/bi")).toBe("bi");
  });

  // Bug attrapé : un `/` au milieu du message (un chemin, une fraction) ouvre la liste.
  it.each(["voir /bi", " /bi", "CA 2026/03", "texte /"])("ne s'ouvre pas pour %j", (texte) => {
    expect(requeteCommande(texte)).toBeNull();
  });

  // Bug attrapé : la liste reste ouverte pendant que l'utilisateur tape sa demande.
  it("se ferme dès que le nom est suivi d'une espace", () => {
    expect(requeteCommande("/bilan mars")).toBeNull();
  });

  // Bug attrapé : un message vide ouvre la liste.
  it("ne s'ouvre pas sur un message vide", () => {
    expect(requeteCommande("")).toBeNull();
  });
});

describe("filtrerSkills", () => {
  // Bug attrapé : une suite vide masque les skills au lieu de tous les montrer.
  it("rend tous les skills pour une suite vide", () => {
    expect(filtrerSkills(SKILLS, "")).toEqual(SKILLS);
  });

  // Bug attrapé : le filtre ignore la suite tapée.
  it("ne garde que les skills dont le nom commence par la suite", () => {
    expect(filtrerSkills(SKILLS, "co").map((s) => s.nom)).toEqual(["comparer"]);
    expect(filtrerSkills(SKILLS, "bil").map((s) => s.nom)).toEqual(["bilan"]);
  });

  // Bug attrapé : le filtre cherche aussi dans la description.
  it("filtre par nom, pas par description", () => {
    expect(filtrerSkills(SKILLS, "segm")).toEqual([]);
  });

  // Bug attrapé : une suite sans correspondance rend toute la liste.
  it("rend une liste vide quand aucun nom ne correspond", () => {
    expect(filtrerSkills(SKILLS, "zz")).toEqual([]);
  });
});

describe("insererCommande", () => {
  // Bug attrapé : le choix s'ajoute à la suite tapée (`/bi/bilan`) au lieu de la remplacer.
  it("remplace la suite tapée par `/nom ` suivi d'une espace", () => {
    expect(insererCommande("/bi", "bilan")).toBe("/bilan ");
  });

  // Bug attrapé : choisir depuis le `/` seul double le `/`.
  it("insère `/nom ` depuis un `/` seul", () => {
    expect(insererCommande("/", "comparer")).toBe("/comparer ");
  });
});
