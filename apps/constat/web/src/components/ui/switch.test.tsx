import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Switch } from "./switch";

// Spec 66, « Interrupteur » : un espace manquant collait deux classes et perdait la taille du
// pouce par défaut (`size-4`, 16 px) et la coupure de sa transition en mouvement réduit.
// jsdom ne calcule pas Tailwind : on lit les classes rendues, une par une.

function classesDe(html: string, slot: string): string[] {
  const balise = html.match(new RegExp(`<[a-z]+\\b[^>]*data-slot="${slot}"[^>]*>`))?.[0];
  if (!balise) throw new Error(`Élément « ${slot} » absent du rendu : ${html}`);
  return (balise.match(/class="([^"]*)"/)?.[1] ?? "").split(/\s+/);
}

const pouce = () => classesDe(renderToStaticMarkup(<Switch aria-label="Essai" />), "switch-thumb");
const fond = () => classesDe(renderToStaticMarkup(<Switch aria-label="Essai" />), "switch");

describe("Switch", () => {
  // Bug attrapé : la classe de taille est collée à la précédente, Tailwind l'ignore et le pouce
  // perd ses 16 px dans la taille par défaut.
  it("donne au pouce sa taille par défaut de 16 px", () => {
    expect(pouce()).toContain("group-data-[size=default]/switch:size-4");
  });

  // Bug attrapé : le pouce glisse encore quand le système demande de réduire les animations.
  it("coupe la transition du pouce en mouvement réduit", () => {
    expect(pouce()).toContain("motion-reduce:transition-none");
  });

  // Bug attrapé : le pouce anime autre chose que sa position (taille, couleur).
  it("n'anime que la position du pouce", () => {
    expect(pouce()).toContain("transition-transform");
    expect(pouce().filter((c) => /^transition-(?!transform$|none$)/.test(c))).toEqual([]);
  });

  // Bug attrapé : le fond garde `transition-all` et anime aussi l'anneau de focus et la taille.
  it("n'anime que la couleur du fond", () => {
    expect(fond()).toContain("transition-colors");
    expect(fond()).not.toContain("transition-all");
  });
});
