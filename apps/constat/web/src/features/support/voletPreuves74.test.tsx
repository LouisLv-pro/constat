// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PreuvesDisponibles } from "@/lib/projets";
import { VoletPreuves } from "./VoletPreuves";

// Spec 74, « Support » : le volet Preuves montre les réserves sous « À vérifier », les éclairages
// en ligne neutre, et ni hypothèse ni consigne ni code interne.
//
// Forme fixée par ces tests : `lire_preuves` rend `reserves` et `eclairages` (voir
// `features/support/avertissements74.test.ts`) et `classe` sur chaque avertissement de
// `provenance.analyses` ; le volet garde un intitulé « À vérifier ».

const RE_CODE = /[A-Z]+_[A-Z_]+/;
const RESERVE = {
  code: "JOINTURE_DEMULTIPLIE",
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "la jointure ventes.id = livraisons.vente_id répète des lignes de ventes",
  analyse: "ca-par-ville",
  diapositives: [{ chemin: "sections[0].diapositives[0]", annexe: false }],
  chiffres: ["1200"],
};
const ECLAIRAGE = {
  code: "SAISONNALITE",
  phrase: "Même mois de l'an passé, pour comparer.",
  detail: "mars 2025 : 400",
  analyse: "ca-par-ville",
};
const HYPOTHESE_TEXTE = "ca_moyen : moyenne sans effectif";

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(cleanup);

function preuves(): PreuvesDisponibles {
  const avertissements = [
    { code: "JOINTURE_DEMULTIPLIE", texte: RESERVE.detail, classe: "demontre" },
    { code: "MOYENNE_SANS_EFFECTIF", texte: HYPOTHESE_TEXTE, classe: "hypothese" },
    { code: "SAISONNALITE", texte: ECLAIRAGE.detail, classe: "contexte" },
  ];
  return {
    confiance: "a_verifier",
    preuves: [],
    provenance: {
      sources: [
        {
          table: "ventes",
          depose_le: "2026-11-02T09:00:00+00:00",
          empreinte: "abc123",
          lignes: 2,
          date_max: null,
        },
      ],
      analyses: [
        {
          id: "ca-par-ville",
          calculee_le: "2026-11-02T09:05:00+00:00",
          certifiee: false,
          avertissements,
        },
      ],
      outils: { duckdb: "1.2.0", rendu: "0.4.0" },
    },
    analyses: [
      {
        id: "ca-par-ville",
        sql: "select ville, sum(ca) as ca from ventes group by ville",
        description: "Chiffre d'affaires par ville",
        choix: { filtres: [], agregats: [] },
        avertissements,
        lignes: [
          { ville: "Lille", ca: 300 },
          { ville: "Lyon", ca: 1200 },
        ],
      },
    ],
    avertissements: ["TITRE_SUJET : sections[0].diapositives[0].titre : écris un message"],
    sens: [],
    reserves: [RESERVE],
    eclairages: [ECLAIRAGE],
  } as unknown as PreuvesDisponibles;
}

describe("VoletPreuves, réserves et éclairages", () => {
  // Bugs attrapés : la réserve absente du volet ou montrée par son code ; l'hypothèse ou la
  // consigne au modèle affichées à l'utilisateur.
  it("montre réserve et éclairage en phrase, sans hypothèse, consigne ni code", () => {
    const { container } = render(
      <VoletPreuves lecture={{ etat: "pret", resultat: preuves() }} projet="ventes" />,
    );

    expect(screen.getAllByText(/À vérifier/).length).toBeGreaterThan(0);
    expect(screen.getByText(RESERVE.phrase)).toBeTruthy();
    expect(screen.getByText(ECLAIRAGE.phrase)).toBeTruthy();
    const texte = container.textContent ?? "";
    expect(texte).not.toContain(HYPOTHESE_TEXTE);
    expect(texte).not.toContain("écris un message");
    expect(texte).not.toMatch(RE_CODE);
  });
});
