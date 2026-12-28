// @vitest-environment jsdom
import type { AssembledToolCall } from "@langchain/react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import type { Enregistrement } from "./enregistrements";
import { EtapesTour } from "./EtapesTour";

// Essai réel du 2026-12-22 : un refus que l'agent corrige seul restait affiché en pavé rouge.

const MOTIF = "Support refusé, rien n'est publié : le nombre 460 000 ne se retrouve pas.";
const PREVU: Enregistrement = {
  objet: "source",
  nature: "refus",
  carte: false,
  avant: null,
  apres: null,
  cle: "",
  empreinte: "",
  libelle: "",
  etat: "refuse",
};

const reussi = (callId: string, name: string) =>
  ({ callId, name, args: {}, status: "finished", output: "ok" }) as unknown as AssembledToolCall;
const refuse = (callId: string, name: string) =>
  ({
    callId,
    name,
    args: {},
    status: "error",
    output: { status: "error", content: MOTIF },
  }) as unknown as AssembledToolCall;

afterEach(cleanup);

function rendre(appels: AssembledToolCall[], enregistrements?: Record<string, Enregistrement>) {
  render(
    <EtapesTour
      appels={appels}
      tourFini
      affichage="resumer"
      memoireEnAttente={false}
      projet="ventes"
      enregistrements={enregistrements}
    />,
  );
}

describe("refus corrigé dans le tour", () => {
  // Bugs attrapés : le motif technique reste étalé en rouge, ou disparaît sans moyen de le lire.
  it("replie le motif d'un support que l'agent a recomposé, et le garde lisible", async () => {
    rendre([refuse("s1", "composer_support"), reussi("s2", "composer_support")]);

    expect(screen.queryByText(MOTIF)).toBeNull();
    expect(screen.getByText("corrigé ensuite")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Raison du refus" }));
    expect(screen.getByText(MOTIF)).toBeTruthy();
  });

  // Bug attrapé : un échec resté sans suite est caché, l'utilisateur croit que tout a marché.
  it.each([
    ["rien ne suit", [refuse("s1", "composer_support")]],
    [
      "la réussite est d'avant",
      [reussi("s0", "composer_support"), refuse("s1", "composer_support")],
    ],
    ["un autre outil réussit", [refuse("s1", "composer_support"), reussi("r1", "interroger")]],
  ])("laisse le motif visible quand %s", (_cas, appels) => {
    rendre(appels);

    expect(screen.getByText(MOTIF)).toBeTruthy();
    expect(screen.queryByText("corrigé ensuite")).toBeNull();
  });

  // Bug attrapé (spec 114) : une note en double dite « corrigé ensuite » parce qu'une autre est écrite.
  it("laisse visible la raison d'un doublon, même si une autre note est retenue ensuite", () => {
    rendre([refuse("n1", "memoriser"), reussi("n2", "memoriser")], {
      n1: { ...PREVU, objet: "note", proche: "- 2026-11-03 : Montants en k€." },
      n2: { ...PREVU, objet: "note", nature: "ajout", carte: true, etat: "fait" },
    });

    expect(screen.getByText(MOTIF)).toBeTruthy();
    expect(screen.queryByText("corrigé ensuite")).toBeNull();
  });

  // Bugs attrapés : « Source : » sans rien derrière ; un refus de l'utilisateur dit « corrigé ».
  it("ne replie que le refus du code, pas celui de l'utilisateur", () => {
    rendre(
      [refuse("e1", "enregistrer"), refuse("e2", "enregistrer"), reussi("e3", "enregistrer")],
      {
        e1: PREVU,
        e2: { ...PREVU, nature: "ajout", carte: true, libelle: "ventes" },
        e3: { ...PREVU, nature: "ajout", carte: true, libelle: "ventes", etat: "fait" },
      },
    );

    expect(screen.getAllByText("corrigé ensuite")).toHaveLength(1);
    expect(screen.getByText("Source")).toBeTruthy();
    expect(screen.getAllByText(MOTIF)).toHaveLength(1);
  });
});
