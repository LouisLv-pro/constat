import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Markdown } from "./Markdown";
import { memesDonnees, positionsUtf16, type NombreConversation } from "./chiffres";

// Le serveur compte en points de code Python : un émoji vaut 1 là où le navigateur compte 2.
function entreePointsDeCode(
  texte: string,
  nombre: string,
  etat: NombreConversation["etat"],
): NombreConversation {
  const unites = texte.indexOf(nombre);
  const debut = Array.from(texte.slice(0, unites)).length;
  return { nombre, debut, fin: debut + Array.from(nombre).length, etat, cellules: [] };
}

describe("positionsUtf16", () => {
  // Bug attrapé : après un émoji, le souligné tombe un caractère trop tôt.
  it("convertit les points de code en unités UTF-16 après un émoji", () => {
    const texte = "Bravo 🎉 Lyon fait 8 % de hausse.";
    const entree = entreePointsDeCode(texte, "8 %", "absent");

    const [converti] = positionsUtf16(texte, [entree]);

    expect(converti).toBeDefined();
    expect(texte.slice(converti!.debut, converti!.fin)).toBe("8 %");
  });

  // Bug attrapé : un nombre mal placé est souligné quand même.
  it("écarte une entrée dont la tranche ne correspond pas au nombre", () => {
    const texte = "Paris fait 420 et Lyon 8 %.";
    const faux: NombreConversation = {
      nombre: "420",
      debut: 0,
      fin: 3,
      etat: "absent",
      cellules: [],
    };

    expect(positionsUtf16(texte, [faux])).toEqual([]);
  });

  it("écarte une entrée hors du texte", () => {
    const hors: NombreConversation = {
      nombre: "8",
      debut: 100,
      fin: 101,
      etat: "absent",
      cellules: [],
    };

    expect(positionsUtf16("court", [hors])).toEqual([]);
  });
});

describe("Markdown avec un émoji avant le nombre", () => {
  it("souligne le bon nombre et pas ses voisins", () => {
    const texte = "🎉🎉 Lyon est à 8 % ce mois.";
    const entree = entreePointsDeCode(texte, "8 %", "absent");

    const html = renderToStaticMarkup(<Markdown chiffres={[entree]}>{texte}</Markdown>);

    expect(html).toMatch(/title="[^"]*"[^>]*>8 %</);
    expect(html.replace(/<[^>]+>/g, "")).toContain("Lyon est à 8 % ce mois.");
  });

  it("ne marque rien quand la tranche ne correspond pas", () => {
    const texte = "Lyon est à 8 % ce mois.";
    const faux: NombreConversation = {
      nombre: "8 %",
      debut: 2,
      fin: 5,
      etat: "absent",
      cellules: [],
    };

    const html = renderToStaticMarkup(<Markdown chiffres={[faux]}>{texte}</Markdown>);

    expect(html).not.toContain("title=");
  });
});

describe("memesDonnees", () => {
  it("compare par valeur", () => {
    expect(memesDonnees({ a: [1] }, { a: [1] })).toBe(true);
    expect(memesDonnees({ a: [1] }, { a: [2] })).toBe(false);
    expect(memesDonnees(undefined, undefined)).toBe(true);
  });
});
