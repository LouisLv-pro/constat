// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { TableauAnalyse } from "./TableauAnalyse";

// Specs 64 et 65 : cadre défilant du tableau, tableau replié à 6 lignes.
//
// Contrat fixé par ces tests :
// - les lignes repliées ne sont pas rendues (ou portent l'attribut `hidden`) : jsdom ne calcule
//   pas les classes Tailwind, une ligne masquée par la seule classe `hidden` compterait ici ;
// - le bouton de dépliage s'intitule exactement « Voir les N lignes ».

afterEach(cleanup);

function lignes(n: number) {
  return Array.from({ length: n }, (_, i) => ({ ville: `Ville ${i + 1}`, ca: (i + 1) * 100 }));
}

function lignesVisibles(conteneur: HTMLElement): HTMLTableRowElement[] {
  return Array.from(conteneur.querySelectorAll<HTMLTableRowElement>("tbody tr")).filter(
    (tr) => !tr.hidden && !tr.closest("[hidden]"),
  );
}

describe("TableauAnalyse, cadre défilant (spec 64)", () => {
  it("le cadre défilant est positionné et contient la légende, qui est rognée avec lui", () => {
    const { container } = render(
      <TableauAnalyse lignes={lignes(24)} colonnes={["ville", "ca"]} legende="Résultat" />,
    );

    const legende = container.querySelector("caption");
    expect(legende?.textContent).toBe("Résultat");
    let cadre: HTMLElement | null = legende?.parentElement ?? null;
    while (cadre && !/\boverflow-(x-|y-)?(auto|scroll|hidden)\b/.test(cadre.className)) {
      cadre = cadre.parentElement;
    }
    expect(cadre, "aucun cadre défilant autour de la légende").not.toBeNull();
    expect(cadre?.className).toMatch(/(^|\s)(relative|absolute|fixed|sticky)(\s|$)/);
  });
});

describe("TableauAnalyse, repli à 6 lignes (spec 65)", () => {
  it("au-delà de 6 lignes, n'affiche que 6 lignes et propose « Voir les N lignes »", () => {
    const { container } = render(<TableauAnalyse lignes={lignes(24)} colonnes={["ville", "ca"]} />);

    expect(lignesVisibles(container)).toHaveLength(6);
    expect(screen.getByRole("button", { name: "Voir les 24 lignes" })).toBeTruthy();
  });

  it("« Voir les N lignes » affiche toutes les lignes et disparaît", async () => {
    const { container } = render(<TableauAnalyse lignes={lignes(24)} colonnes={["ville", "ca"]} />);

    await userEvent.click(screen.getByRole("button", { name: "Voir les 24 lignes" }));

    const visibles = lignesVisibles(container);
    expect(visibles).toHaveLength(24);
    expect(visibles.at(-1)?.textContent).toContain("Ville 24");
    expect(screen.queryByRole("button", { name: /^Voir les \d+ lignes$/ })).toBeNull();
  });

  it("à exactement 6 lignes, tout est affiché sans bouton de dépliage", () => {
    const { container } = render(<TableauAnalyse lignes={lignes(6)} colonnes={["ville", "ca"]} />);

    expect(lignesVisibles(container)).toHaveLength(6);
    expect(screen.queryByRole("button", { name: /^Voir les \d+ lignes$/ })).toBeNull();
  });
});
