// @vitest-environment jsdom
import type { AssembledToolCall } from "@langchain/react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { definirClient } from "@/lib/projets";
import type { Enregistrement } from "./enregistrements";
import { EtapesTour } from "./EtapesTour";

// Spec 92 : « Annuler » est la contrepartie de l'écriture sans carte, il reste donc à l'écran.

const PANNE: Enregistrement = {
  objet: "evenement",
  nature: "ajout",
  carte: false,
  avant: null,
  apres: { debut: "2026-03-12", titre: "panne de paiement" },
  cle: "cle-7",
  empreinte: "empreinte-7",
  libelle: "2026-03-12, panne de paiement",
  etat: "fait",
};

const appel = (callId: string, name: string) =>
  ({ callId, name, args: {}, status: "finished", output: "ok" }) as unknown as AssembledToolCall;

afterEach(() => {
  cleanup();
  definirClient(undefined);
});

function rendreTour() {
  return render(
    <EtapesTour
      appels={[appel("t1", "interroger"), appel("t2", "interroger"), appel("t3", "enregistrer")]}
      tourFini
      affichage="resumer"
      memoireEnAttente={false}
      projet="ventes"
      enregistrements={{ t3: PANNE }}
    />,
  );
}

const tourRelu = (annules?: string[]) => (
  <EtapesTour
    appels={[appel("u1", "enregistrer"), appel("u2", "enregistrer")]}
    tourFini
    affichage="resumer"
    memoireEnAttente={false}
    projet="ventes"
    enregistrements={{ u1: PANNE, u2: { ...PANNE, libelle: "2026-04-02, grève" } }}
    annules={annules}
  />
);

describe("ajout direct dans un tour fini", () => {
  // Bugs attrapés : l'ajout replié sous le résumé, « Annuler » hors de vue ; un résumé qui compte
  // ce qu'il ne cache pas ; « Annuler » qui revient quand l'étape est remontée.
  it("reste visible hors du résumé, et « Annulé » survit au remontage", async () => {
    const wait = vi
      .fn()
      .mockResolvedValue({ ok: true, erreur: null, resultat: { etat: "retire" } });
    definirClient({ runs: { wait } });
    const { unmount } = rendreTour();

    expect(screen.getByRole("button", { name: "2 requêtes" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: /^Annuler/ }));
    expect(await screen.findByText(/^Annulé/)).toBeTruthy();

    unmount();
    rendreTour();

    expect(screen.getByText(/^Annulé/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: /^Annuler/ })).toBeNull();
  });

  // Bug attrapé : après un rechargement, le fil s'affiche avant le projet, et l'ajout annulé reste
  // dit « enregistré » avec son bouton.
  it("dit « annulé » quand le projet relu le dit, pour cet ajout seulement", () => {
    const { rerender } = render(tourRelu());
    expect(screen.getAllByText("enregistré")).toHaveLength(2);

    rerender(tourRelu(["u1"]));

    expect(screen.getAllByText("annulé")).toHaveLength(1);
    expect(screen.getAllByText("enregistré")).toHaveLength(1);
    const [reste, ...autres] = screen.getAllByRole("button", { name: /^Annuler/ });
    expect(reste?.getAttribute("aria-label")).toContain("grève");
    expect(autres).toEqual([]);
  });
});
