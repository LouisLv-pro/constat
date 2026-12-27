// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import { ReservesSupport } from "./ReservesSupport";
import { alertesVersion, type FicheVersion } from "./versions";

// Spec 74 : le bloc « Réserves » du support, monté tel que Support.tsx le rend. Une réserve en
// phrase (analyse, diapositive, chiffres touchés), un éclairage replié, aucune consigne au modèle,
// aucune hypothèse, aucun code interne.

const RE_CODE = /[A-Z]+_[A-Z_]+/;
const RESERVE = {
  code: "JOINTURE_DEMULTIPLIE",
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "la jointure ventes.id = livraisons.vente_id répète des lignes de ventes",
  analyse: "ca-joint",
  diapositives: [{ chemin: "sections[0].diapositives[1]", annexe: false }],
  chiffres: ["420", "310"],
};
const ECLAIRAGE = {
  code: "SAISONNALITE",
  phrase: "Le même mois de l'an passé est donné pour comparer.",
  detail: "mars 2025 : 400",
  analyse: "ca-joint",
};
const fiche: FicheVersion = {
  support: "bilan",
  version: 1,
  titre: "Bilan",
  diapositives: 2,
  avertissements: ["TITRE_SUJET : sections[0].diapositives[0].titre : écris un message"],
  provenance: {
    analyses: [
      {
        id: "ca-joint",
        avertissements: [{ code: "MOYENNE_DE_MOYENNES", texte: "moyenne de moyennes" }],
      },
    ],
  },
  reserves: [RESERVE],
  eclairages: [ECLAIRAGE],
};

afterEach(cleanup);

describe("ReservesSupport", () => {
  // Bugs attrapés : la réserve montrée par son code ou sans la diapositive et les chiffres qu'elle
  // touche ; une consigne ou une hypothèse affichée comme réserve ; l'éclairage déplié d'office.
  it("montre la réserve en phrase avec sa diapositive et ses chiffres, sans consigne ni code", async () => {
    const { container } = render(
      <ReservesSupport alertes={alertesVersion([fiche], 1)} nonVerifies={null} />,
    );

    expect(screen.getByText("Réserves")).toBeTruthy();
    expect(screen.getByText(RESERVE.phrase)).toBeTruthy();
    expect(container.textContent).toContain("Analyse ca-joint");
    expect(container.textContent).toContain("Section 1, diapositive 2");
    expect(container.textContent).toContain("chiffres touchés : 420, 310");
    expect(container.textContent).not.toContain("écris un message");
    expect(container.textContent).not.toContain("moyenne de moyennes");
    expect(screen.queryByText(ECLAIRAGE.phrase)).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: /éclairage/i }));

    expect(screen.getByText(ECLAIRAGE.phrase)).toBeTruthy();
    expect(container.textContent ?? "").not.toMatch(RE_CODE);
  });

  // Bug attrapé : un support sans réserve affiche un bloc « Réserves » vide.
  it("ne montre pas le bloc sans réserve", () => {
    render(
      <ReservesSupport
        alertes={alertesVersion([{ ...fiche, reserves: [], eclairages: [] }], 1)}
        nonVerifies={null}
      />,
    );

    expect(screen.queryByText("Réserves")).toBeNull();
  });
});
