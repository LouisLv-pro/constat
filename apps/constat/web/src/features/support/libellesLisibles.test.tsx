// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { PreuvesDisponibles } from "@/lib/projets";
import { ListeTextesARevoir } from "./ListeTextesARevoir";
import { VoletPreuves } from "./VoletPreuves";
import { libelleChamp } from "./edition";
import { libelleChampPreuve } from "./preuves";

// Spec 47 : un libellé lisible tiré du chemin, jamais le chemin ni une clé du serveur tels quels.

afterEach(cleanup);

describe("libellés des textes d'un support", () => {
  it.each([
    ["points[0]", "Point 1"],
    ["encadres[2]", "Encadré 3"],
  ])("nomme %s « %s » dans les preuves", (champ, attendu) => {
    expect(libelleChampPreuve(champ)).toBe(attendu);
  });

  it.each([
    ["sections[0].diapositives[1].points[0]", "Diapositive 2 : point 1"],
    ["sections[1].diapositives[0].encadres[2]", "Section 2, diapositive 1 : encadré 3"],
  ])("nomme %s « %s » en édition", (chemin, attendu) => {
    expect(libelleChamp(chemin)).toBe(attendu);
  });

  it("un texte à revoir et sa proposition portent le libellé, pas le chemin", () => {
    render(
      <ListeTextesARevoir
        textes={[
          {
            chemin: "sections[1].diapositives[0].commentaire",
            texte: "Le magasin réalise 387 560 € de ventes.",
            nombres: ["387 560"],
            proposition: "Le magasin réalise 390 000 € de ventes.",
          },
        ]}
        occupe={false}
        onRejouer={() => undefined}
      />,
    );

    const libelle = "Section 2, diapositive 1 : commentaire";
    expect(
      screen.getByRole("textbox", { name: `${libelle} (chiffres en cause : 387 560)` }),
    ).toBeTruthy();
    expect(
      screen.getByRole("button", { name: `Reprendre la proposition pour ${libelle}` }),
    ).toBeTruthy();
  });

  it("les choix d'une analyse sont nommés en français", () => {
    const resultat: PreuvesDisponibles = {
      confiance: "verifie",
      preuves: [],
      provenance: { sources: [], analyses: [], outils: { duckdb: "1.2.0", rendu: "0.4.0" } },
      analyses: [
        {
          id: "ca-par-ville",
          sql: "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville",
          description: "Chiffre d'affaires par ville",
          choix: { tables: ["ventes"], groupes: ["ville"] },
          avertissements: [],
          lignes: [{ ville: "Lyon", ca: 1200 }],
        },
      ],
    };
    render(<VoletPreuves lecture={{ etat: "pret", resultat }} projet="ventes" />);

    expect(screen.getAllByRole("term").map((terme) => terme.textContent)).toEqual([
      "Tables :",
      "Groupes :",
    ]);
  });
});
