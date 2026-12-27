import { describe, expect, it } from "vitest";

// Spec 09, « Saisie » : touches de la zone de saisie multiligne, fonctions pures.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/saisie.ts` :
// - `actionTouche(touche, contexte)` : `touche` = `{ key, shiftKey, isComposing? }` (un
//   `KeyboardEvent` convient) ; `contexte` = `{ listeOuverte, valeur, dernierEnvoye }`
//   (`dernierEnvoye` : dernier message envoyé du fil, ou `null`). Rend ce que la zone fait :
//   "envoyer" | "saut-de-ligne" | "choisir-option" | "rappeler" | "aucune".
//   "aucune" : la zone ne fait rien de plus que le navigateur (frappe, déplacement du curseur,
//   flèches de la liste) ;
// - `lignesSaisie(texte, min = 1, max = 8)` : hauteur de la zone en lignes, de 1 à 8.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Touche {
  key: string;
  shiftKey: boolean;
  isComposing?: boolean;
}
interface Contexte {
  listeOuverte: boolean;
  valeur: string;
  dernierEnvoye: string | null;
}
type Action = "envoyer" | "saut-de-ligne" | "choisir-option" | "rappeler" | "aucune";
interface ModuleSaisie {
  actionTouche: (touche: Touche, contexte: Contexte) => Action;
  lignesSaisie: (texte: string, min?: number, max?: number) => number;
}

const CHEMIN = "./saisie";

async function charger(): Promise<ModuleSaisie> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleSaisie;
}

const touche = (key: string, shiftKey = false, isComposing = false): Touche => ({
  key,
  shiftKey,
  isComposing,
});
const contexte = (surcharge: Partial<Contexte> = {}): Contexte => ({
  listeOuverte: false,
  valeur: "Bonjour",
  dernierEnvoye: null,
  ...surcharge,
});

describe("actionTouche, Entrée", () => {
  // Bug attrapé : Entrée va à la ligne (comme un textarea nu) et le message ne part jamais.
  it("envoie le message", async () => {
    const { actionTouche } = await charger();

    expect(actionTouche(touche("Enter"), contexte())).toBe("envoyer");
  });

  // Bug attrapé : Maj+Entrée envoie : impossible d'écrire un message de plusieurs lignes.
  it("avec Maj va à la ligne", async () => {
    const { actionTouche } = await charger();

    expect(actionTouche(touche("Enter", true), contexte())).toBe("saut-de-ligne");
  });

  // Bug attrapé : Entrée envoie le texte tapé au lieu de choisir l'option de la liste ouverte.
  it("dans une liste de complétion ouverte choisit l'option active", async () => {
    const { actionTouche } = await charger();

    expect(actionTouche(touche("Enter"), contexte({ listeOuverte: true, valeur: "/bi" }))).toBe(
      "choisir-option",
    );
  });

  // Bug attrapé : un message vide part (tour inutile, brouillon vidé).
  it("dans une saisie vide ou faite d'espaces n'envoie rien", async () => {
    const { actionTouche } = await charger();

    expect(actionTouche(touche("Enter"), contexte({ valeur: "" }))).toBe("aucune");
    expect(actionTouche(touche("Enter"), contexte({ valeur: "  \n " }))).toBe("aucune");
  });

  // Bug attrapé : valider un caractère en cours de composition (clavier japonais, accent mort)
  // envoie le message.
  it("pendant une composition de texte n'envoie rien", async () => {
    const { actionTouche } = await charger();

    expect(actionTouche(touche("Enter", false, true), contexte())).toBe("aucune");
  });
});

describe("actionTouche, flèche haut", () => {
  // Bug attrapé : le rappel ne marche pas, il faut retaper le dernier message.
  it("dans une saisie vide reprend le dernier message envoyé", async () => {
    const { actionTouche } = await charger();

    expect(
      actionTouche(touche("ArrowUp"), contexte({ valeur: "", dernierEnvoye: "CA par ville ?" })),
    ).toBe("rappeler");
  });

  // Bug attrapé : la flèche haut écrase le texte en cours de frappe par le dernier message.
  it("dans une saisie non vide ne change rien", async () => {
    const { actionTouche } = await charger();

    expect(
      actionTouche(
        touche("ArrowUp"),
        contexte({ valeur: "plutôt par trimestre", dernierEnvoye: "CA par ville ?" }),
      ),
    ).toBe("aucune");
  });

  // Bug attrapé : sans message envoyé, la flèche vide la saisie ou lève une erreur.
  it("sans message déjà envoyé ne fait rien", async () => {
    const { actionTouche } = await charger();

    expect(actionTouche(touche("ArrowUp"), contexte({ valeur: "", dernierEnvoye: null }))).toBe(
      "aucune",
    );
  });

  // Bug attrapé : la flèche haut d'une liste ouverte (changer d'option) rappelle le dernier
  // message et remplace la saisie vide qui ouvre la liste.
  it("dans une liste de complétion ouverte laisse la liste choisir", async () => {
    const { actionTouche } = await charger();

    expect(
      actionTouche(
        touche("ArrowUp"),
        contexte({ listeOuverte: true, valeur: "", dernierEnvoye: "CA par ville ?" }),
      ),
    ).toBe("aucune");
  });
});

describe("lignesSaisie", () => {
  // Bug attrapé : une zone vide ou d'une ligne a une hauteur nulle.
  it("compte une ligne pour un texte vide ou d'une ligne", async () => {
    const { lignesSaisie } = await charger();

    expect(lignesSaisie("")).toBe(1);
    expect(lignesSaisie("Bonjour")).toBe(1);
  });

  // Bug attrapé : la zone ne grandit pas avec les retours à la ligne.
  it("grandit d'une ligne par retour à la ligne", async () => {
    const { lignesSaisie } = await charger();

    expect(lignesSaisie("a\nb")).toBe(2);
    expect(lignesSaisie("a\nb\nc\nd")).toBe(4);
    expect(lignesSaisie("a\n")).toBe(2);
  });

  // Bug attrapé : la zone grandit sans fin et repousse la conversation hors de la fenêtre.
  it("plafonne à 8 lignes", async () => {
    const { lignesSaisie } = await charger();

    expect(lignesSaisie(Array.from({ length: 8 }, () => "x").join("\n"))).toBe(8);
    expect(lignesSaisie(Array.from({ length: 30 }, () => "x").join("\n"))).toBe(8);
  });
});
