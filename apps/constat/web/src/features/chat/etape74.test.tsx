// @vitest-environment jsdom
import type { ComponentType } from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Etape } from "./Etape";

// Spec 74, « Chat (spec 09) » : dans l'étape d'une requête, une réserve (`demontre`) montre sa
// phrase puis son détail sous « À vérifier » ; un éclairage (`contexte`) est une ligne neutre et
// repliée ; une hypothèse n'apparaît pas ; aucun code interne n'est affiché.
//
// Forme fixée par ces tests (la spec ne la nomme pas) : `Etape` reçoit le message d'outil du fil
// par la prop `message` (`{ type: "tool", tool_call_id, content, artifact? }`) et lit
// `artifact.avertissements` ; le titre « À vérifier » est gardé (cible de « Voir l'avertissement ») ;
// l'éclairage se déplie par un contrôle dont le nom contient « éclairage ».

const EtapeAvecMessage = Etape as unknown as ComponentType<Record<string, unknown>>;
const RE_CODE = /[A-Z]+_[A-Z_]+/;

const RESERVE = {
  code: "JOINTURE_DEMULTIPLIE",
  classe: "demontre",
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "la jointure ventes.id = livraisons.vente_id répète des lignes de ventes",
};
const HYPOTHESE = {
  code: "MOYENNE_SANS_EFFECTIF",
  classe: "hypothese",
  phrase: "Une moyenne est rendue sans son effectif.",
  detail: "ca_moyen : moyenne sans effectif",
};
const ECLAIRAGE = {
  code: "SAISONNALITE",
  classe: "contexte",
  phrase: "Même mois de l'an passé, pour comparer.",
  detail: "mars 2025 : 400",
};
const TEXTE =
  "Résultat : 3 lignes.\n\nÀ vérifier :\n- " + RESERVE.detail + "\n- " + HYPOTHESE.detail;

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(cleanup);

function rendre(avertissements: unknown[] | null) {
  const appel = {
    callId: "c1",
    id: "c1",
    name: "interroger",
    namespace: [],
    input: {
      sql: "select ville, sum(ca) as ca from ventes group by ville",
      id: "ca",
      description: "CA",
    },
    args: {
      sql: "select ville, sum(ca) as ca from ventes group by ville",
      id: "ca",
      description: "CA",
    },
    status: "finished",
    output: TEXTE,
    error: undefined,
  };
  const message = {
    type: "tool",
    tool_call_id: "c1",
    content: TEXTE,
    status: "success",
    ...(avertissements === null ? {} : { artifact: { avertissements } }),
  };
  return render(<EtapeAvecMessage appel={appel} message={message} projet="ventes" />);
}

describe("Etape, avertissements classés", () => {
  // Bugs attrapés : la réserve montrée par son code, ou sans son détail ; l'hypothèse affichée ;
  // le titre « À vérifier » perdu (« Voir l'avertissement » n'a plus de cible).
  it("montre la réserve en phrase puis détail sous « À vérifier », sans l'hypothèse ni code", () => {
    const { container } = rendre([HYPOTHESE, RESERVE]);

    expect(screen.getByText("À vérifier")).toBeTruthy();
    expect(screen.getByText(RESERVE.phrase)).toBeTruthy();
    expect(container.textContent).toContain(RESERVE.detail);
    expect(container.textContent).not.toContain(HYPOTHESE.phrase);
    expect(container.textContent).not.toContain(HYPOTHESE.detail);
    expect(container.textContent ?? "").not.toMatch(RE_CODE);
  });

  // Bug attrapé : un éclairage présenté comme une alerte (sous « À vérifier »), ou déplié d'office.
  it("montre un éclairage seul comme une ligne neutre et repliée", async () => {
    const { container } = rendre([ECLAIRAGE]);

    expect(screen.queryByText("À vérifier")).toBeNull();
    expect(screen.queryByText(ECLAIRAGE.phrase)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: /éclairage/i }));
    expect(screen.getByText(ECLAIRAGE.phrase)).toBeTruthy();
    expect(screen.queryByText("À vérifier")).toBeNull();
    expect(container.textContent ?? "").not.toMatch(RE_CODE);
  });

  // Bug attrapé : un fil d'avant la spec affiche encore les lignes relues dans le texte rendu au
  // modèle.
  it("sans artifact, n'affiche aucun avertissement", () => {
    const { container } = rendre(null);

    expect(screen.queryByText("À vérifier")).toBeNull();
    expect(container.textContent).not.toContain(RESERVE.detail);
  });
});
