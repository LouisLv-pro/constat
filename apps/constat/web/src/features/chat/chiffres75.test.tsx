// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CelluleChiffre, NombreConversation } from "./chiffres";
import { Markdown } from "./Markdown";

// Spec 75, § 6 : un nombre `retrouve` par un calcul (`calcul` : `total`, `ecart`, `part`,
// `variation`, `rapport`) s'ouvre comme aujourd'hui sur sa première cellule ; sa bulle dit
// « Calculé à partir de cellules de l'analyse (écart) ».
//
// Forme fixée par ces tests (la spec ne nomme que `calcul?` et la phrase) : la bulle est portée,
// comme celle d'un nombre absent, par un `title` ou un texte du nombre rendu ; seul le libellé de
// l'écart est donné par la spec, les autres ne sont pas éprouvés ici.

afterEach(() => {
  cleanup();
});

const BULLE_ECART = "Calculé à partir de cellules de l'analyse (écart)";
const TEXTE = "Paris devance Lyon de 110 cette année.";

const PARIS: CelluleChiffre = {
  analyse: "ca-par-ville",
  colonne: "ca",
  ligne: 1,
  repere: { ville: "Paris" },
};
const LYON: CelluleChiffre = {
  analyse: "ca-par-ville",
  colonne: "ca",
  ligne: 2,
  repere: { ville: "Lyon" },
};

function nombre110(calcul?: string): NombreConversation {
  const debut = TEXTE.indexOf("110");
  return {
    nombre: "110",
    debut,
    fin: debut + 3,
    etat: "retrouve",
    cellules: [PARIS, LYON],
    ...(calcul ? { calcul } : {}),
  } as NombreConversation;
}

describe("nombre retrouvé par un calcul", () => {
  // Bug attrapé : le nombre calculé rendu comme une simple cellule, sans dire qu'il vient d'un
  // calcul (l'utilisateur ne retrouve pas 110 dans la cellule ouverte et croit à une erreur).
  it("porte la bulle du calcul", () => {
    const { container } = render(<Markdown chiffres={[nombre110("ecart")]}>{TEXTE}</Markdown>);

    expect(container.innerHTML).toContain(BULLE_ECART);
  });

  // Bug attrapé : la bulle du calcul posée sur tout nombre retrouvé, même tiré d'une seule cellule.
  it("ne porte pas la bulle du calcul sans calcul", () => {
    const { container } = render(<Markdown chiffres={[nombre110()]}>{TEXTE}</Markdown>);

    expect(container.innerHTML).not.toContain("Calculé à partir");
  });

  // Bug attrapé : le nombre calculé n'est plus cliquable, ou ouvre la seconde opérande.
  it("ouvre sa première cellule", async () => {
    const onOuvrir = vi.fn();
    const entree = nombre110("ecart");
    render(
      <Markdown chiffres={[entree]} onOuvrirPreuve={onOuvrir}>
        {TEXTE}
      </Markdown>,
    );

    await userEvent.click(screen.getByRole("button", { name: /110/ }));

    expect(onOuvrir).toHaveBeenCalledTimes(1);
    expect(onOuvrir.mock.calls[0]?.[0]).toEqual(PARIS);
  });
});
