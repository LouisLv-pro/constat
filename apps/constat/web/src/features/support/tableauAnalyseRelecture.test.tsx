// @vitest-environment jsdom
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { TableauAnalyse } from "./TableauAnalyse";

// Relecture des specs 64 et 65 : le cadre du tableau ne retient que le défilement horizontal,
// la cellule prouvée n'est amenée dans la vue que par le cadre (jamais un ancêtre), et le repli
// est désactivable pour « Voir le résultat » dans le fil.

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function lignes(n: number) {
  return Array.from({ length: n }, (_, i) => ({ ville: `Ville ${i + 1}`, ca: (i + 1) * 100 }));
}

function cadreDe(container: HTMLElement): HTMLElement {
  const cadre = container.querySelector("table")?.parentElement;
  if (!cadre) throw new Error("aucun cadre autour du tableau");
  return cadre;
}

function jetons(el: Element): string[] {
  return (el.getAttribute("class") ?? "").split(/\s+/);
}

describe("TableauAnalyse, défilement du cadre", () => {
  it("le cadre ne retient que le défilement horizontal, la molette verticale passe au parent", () => {
    const { container } = render(<TableauAnalyse lignes={lignes(3)} colonnes={["ville", "ca"]} />);

    const classes = jetons(cadreDe(container));
    expect(classes).toContain("overscroll-x-contain");
    expect(classes).not.toContain("overscroll-contain");
    expect(classes).not.toContain("overscroll-y-contain");
  });

  it("amène la cellule prouvée dans la vue en défilant le cadre de côté, sans scrollIntoView", () => {
    const scrollIntoView = vi.fn();
    Element.prototype.scrollIntoView = scrollIntoView;
    const defilements: { el: Element; valeur: number }[] = [];
    vi.spyOn(HTMLElement.prototype, "scrollLeft", "set").mockImplementation(function (
      this: HTMLElement,
      valeur: number,
    ) {
      defilements.push({ el: this, valeur });
    });
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (
      this: HTMLElement,
    ) {
      // Cadre de 0 à 200 px ; la cellule prouvée est à 300-400 px, hors du cadre à droite.
      const prouvee = this.getAttribute("data-prouvee") === "true" && this.tagName === "TD";
      return prouvee
        ? DOMRect.fromRect({ x: 300, y: 0, width: 100, height: 20 })
        : DOMRect.fromRect({ x: 0, y: 0, width: 200, height: 100 });
    });

    const { container } = render(
      <TableauAnalyse
        lignes={lignes(3)}
        colonnes={["ville", "ca"]}
        prouvee={{ colonne: "ca", ligne: 2 }}
      />,
    );

    expect(scrollIntoView).not.toHaveBeenCalled();
    expect(defilements).toHaveLength(1);
    expect(defilements[0]?.el).toBe(cadreDe(container));
    expect(defilements[0]?.valeur).toBe(200);
  });
});

describe("TableauAnalyse, repli désactivé", () => {
  it("sans repli, affiche toutes les lignes dans un cadre de hauteur limitée, en-tête collant", () => {
    const { container, queryByRole } = render(
      <TableauAnalyse lignes={lignes(24)} colonnes={["ville", "ca"]} replie={false} />,
    );

    expect(container.querySelectorAll("tbody tr")).toHaveLength(24);
    expect(queryByRole("button", { name: /^Voir les \d+ lignes$/ })).toBeNull();
    expect(jetons(cadreDe(container))).toContain("max-h-72");
    expect(jetons(container.querySelector("thead")!)).toContain("sticky");
  });
});
