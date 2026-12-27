// @vitest-environment jsdom
import type { ComponentProps } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Etape } from "./Etape";

// Spec 95 : dépliée, l'étape « Requête » montre son intitulé en entier et son SQL mis en forme.

const INTITULE = "Chiffre d'affaires par ville, de la plus forte à la plus faible, sur l'année";
const SIMPLE = "SELECT ville FROM ventes WHERE annee = 2025 ORDER BY ville";
const CTE = "WITH t AS (SELECT ville FROM ventes) SELECT ville FROM t";

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function rendre(sql: string) {
  const args = { sql, id: "ca", description: INTITULE };
  const appel = {
    callId: "c1",
    id: "c1",
    name: "interroger",
    namespace: [],
    input: args,
    args,
    status: "finished",
    output: "Résultat : 3 lignes.",
    error: undefined,
  } as unknown as ComponentProps<typeof Etape>["appel"];
  const utilisateur = userEvent.setup();
  const { container } = render(<Etape appel={appel} projet="ventes" />);
  const intitule = () => screen.getByText(/^Requête : /);
  const deplier = () => utilisateur.click(screen.getByRole("button", { name: /Requête :/ }));
  return { container, utilisateur, intitule, deplier };
}

describe("Etape, requête lisible (spec 95)", () => {
  // Bugs attrapés : SQL laissé sur une ligne avec défilement horizontal ; fil resté sur
  // `formaterSql`, qui ne découpe pas une CTE.
  it.each([
    ["simple", SIMPLE, ["SELECT ville", "FROM ventes", "WHERE annee = 2025", "ORDER BY ville"]],
    [
      "à CTE",
      CTE,
      ["WITH t AS (", "  SELECT ville", "  FROM ventes", ")", "SELECT ville", "FROM t"],
    ],
  ])("dépliée, affiche une requête %s une clause par ligne", async (_cas, sql, attendu) => {
    const { container, deplier } = rendre(sql);

    await deplier();

    const pre = container.querySelector("pre");
    expect(pre?.textContent?.split("\n")).toEqual(attendu);
    expect(pre?.classList.contains("whitespace-pre-wrap")).toBe(true);
    expect(container.querySelector(".overflow-x-auto")).toBeNull();
  });

  // Bugs attrapés : intitulé encore coupé une fois déplié, ou jamais coupé une fois replié.
  it("ne coupe l'intitulé que repliée", async () => {
    const { intitule, deplier } = rendre(SIMPLE);
    expect(intitule().classList.contains("truncate")).toBe(true);

    await deplier();
    expect(intitule().classList.contains("truncate")).toBe(false);
    expect(intitule().textContent).toBe(`Requête : ${INTITULE}`);

    await deplier();
    expect(intitule().classList.contains("truncate")).toBe(true);
  });

  // Bug attrapé : la copie prend le texte mis en forme (retours à la ligne et retraits).
  it("copie le SQL d'origine, pas le texte mis en forme", async () => {
    const { utilisateur, deplier } = rendre(CTE);
    const ecrire = vi.spyOn(navigator.clipboard, "writeText");

    await deplier();
    await utilisateur.click(screen.getByRole("button", { name: /Copier le SQL/ }));

    expect(ecrire).toHaveBeenCalledExactlyOnceWith(CTE);
  });
});
