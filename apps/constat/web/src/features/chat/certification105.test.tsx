// @vitest-environment jsdom
import type { AssembledToolCall } from "@langchain/react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import type { RequeteCertifiee } from "@/lib/projets";
import { EtapesTour } from "./EtapesTour";
import { suitesDuTour } from "./suggestions";

const appel = (id: string) =>
  ({
    callId: `appel-${id}`,
    name: "interroger",
    args: { id, sql: "SELECT 1", description: "Une analyse" },
    status: "finished",
    output: "ok",
  }) as unknown as AssembledToolCall;

afterEach(cleanup);

describe("certification depuis l'étape (spec 30)", () => {
  const rendre = (certifiees: { id: string }[]) =>
    render(
      <EtapesTour
        appels={[appel("ca-par-ville")]}
        tourFini
        affichage="tout"
        memoireEnAttente={false}
        projet="ventes"
        question="Donne les ventes par ville"
        certifiees={certifiees as RequeteCertifiee[]}
      />,
    );

  // Bug attrapé : la fiche s'ouvre vide, il faut retaper la question qui vient d'être posée.
  it("la fiche porte la question du tour", async () => {
    rendre([]);
    await userEvent.click(screen.getByRole("button", { name: "Certifier l'analyse ca-par-ville" }));

    expect((await screen.findByRole<HTMLTextAreaElement>("textbox")).value).toBe(
      "Donne les ventes par ville",
    );
  });

  // Bug attrapé : après un rechargement, une analyse certifiée se propose encore à la certification.
  it("une analyse certifiée du projet porte l'insigne", () => {
    rendre([{ id: "ca-par-ville" }]);

    expect(screen.getByText("Certifiée")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Certifier/ })).toBeNull();
  });
});

describe("suite « Certifier cette requête »", () => {
  const tour = {
    enCours: false,
    saisie: "",
    actif: true,
    aAnalyse: true,
    aSupport: false,
    supportAVerifier: false,
    refusSansSuite: false,
    requeteAvecAvertissement: false,
  };
  const actions = (certifiee: boolean) =>
    suitesDuTour({ ...tour, certifiee }).map((suite) => suite.action);

  // Bug attrapé : la suite revient alors que la requête du tour est déjà certifiée.
  it("disparaît quand les analyses du tour sont certifiées", () => {
    expect(actions(false)).toEqual(["faire_support", "certifier"]);
    expect(actions(true)).toEqual(["faire_support"]);
  });
});
