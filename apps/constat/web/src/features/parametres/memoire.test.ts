import { describe, expect, it } from "vitest";
import { suivreMemoire } from "./memoire";

const NOTE = "- 2026-12-24 : Livraison comprise.\n";

describe("suivreMemoire", () => {
  // Bug attrapé : la note retenue par l'agent pendant la saisie est effacée à l'enregistrement.
  it.each([
    ["mémoire vide", "", NOTE, "Montants en k€", `Montants en k€\n${NOTE}`],
    ["dernière ligne finie", "- a\n", `- a\n${NOTE}`, "- a\n- b\n", `- a\n- b\n${NOTE}`],
    ["dernière ligne sans fin", "a", `a\n${NOTE}`, "a corrigé", `a corrigé\n${NOTE}`],
    ["brouillon vidé", "- a\n", `- a\n${NOTE}`, "", NOTE],
  ])("met les lignes ajoutées à la fin du brouillon : %s", (_, ancienne, nouvelle, lu, attendu) => {
    expect(suivreMemoire(ancienne, nouvelle, lu)).toEqual({ texte: attendu, avis: "ajout" });
  });

  // Bug attrapé : « ab » pris pour un prolongement de « a », dont la ligne a en fait changé.
  it.each([
    ["autre texte", "- a\n- b\n", "- a\n"],
    ["dernière ligne modifiée", "a", "ab"],
  ])("garde le brouillon et le dit quand l'ancien texte a changé : %s", (_, ancienne, nouvelle) => {
    expect(suivreMemoire(ancienne, nouvelle, "ma saisie")).toEqual({
      texte: "ma saisie",
      avis: "conflit",
    });
  });

  it("un texte intact suit la mémoire sans rien annoncer", () => {
    expect(suivreMemoire("- a\n", `- a\n${NOTE}`, "- a\n")).toEqual({
      texte: `- a\n${NOTE}`,
      avis: null,
    });
  });

  // Bug attrapé : la mémoire relue après son propre enregistrement s'ajoute une seconde fois.
  it("retrouver son propre envoi ne change pas la saisie, même reprise entre-temps", () => {
    expect(suivreMemoire("", "envoyé", "envoyé")).toEqual({ texte: "envoyé", avis: null });
    expect(suivreMemoire("envoyé", "envoyé", "envoyé, puis")).toEqual({
      texte: "envoyé, puis",
      avis: null,
    });
  });
});
