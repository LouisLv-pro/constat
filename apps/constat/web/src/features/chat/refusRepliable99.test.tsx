// @vitest-environment jsdom
import type { AssembledToolCall } from "@langchain/react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it } from "vitest";
import type { Enregistrement } from "./enregistrements";
import { EtapesTour } from "./EtapesTour";
import { etapeDeAppel, type AffichageEtapes } from "./etapes";

// Spec 99 : l'agent recompose dans le message suivant. Chaque message rend son propre
// `EtapesTour` pendant le tour, et toujours avec l'affichage « Tout ».

const MOTIF = "Support refusé : le nombre 12 ne se retrouve pas.";

const appel = (callId: string, name: string, refus: boolean) =>
  ({
    callId,
    name,
    args: {},
    status: refus ? "error" : "finished",
    output: refus ? { status: "error", content: MOTIF } : "ok",
  }) as unknown as AssembledToolCall;

const REFUS = appel("s1", "composer_support", true);
const REUSSITE = appel("s2", "composer_support", false);

afterEach(cleanup);

/** Le message qui porte `appels`, dans un tour qui porte `appelsDuTour`. */
function message(
  appels: AssembledToolCall[],
  appelsDuTour: AssembledToolCall[],
  options: {
    tourFini: boolean;
    affichage?: AffichageEtapes;
    enregistrements?: Record<string, Enregistrement>;
  },
) {
  return (
    <EtapesTour
      appels={appels}
      appelsDuTour={appelsDuTour}
      affichage={options.affichage ?? "resumer"}
      tourFini={options.tourFini}
      memoireEnAttente={false}
      projet="ventes"
      enregistrements={options.enregistrements}
    />
  );
}

const bouton = () => screen.getByRole("button", { name: "Raison du refus" });

describe("refus dans le fil", () => {
  // Bug attrapé : seuls les appels du même message sont comparés, le pavé rouge reste.
  it.each([
    ["pendant le tour", { tourFini: false }],
    ["avec l'affichage « Tout »", { tourFini: true, affichage: "tout" as const }],
  ])("replie un refus corrigé dans le message suivant %s", async (_cas, options) => {
    render(message([REFUS], [REFUS, REUSSITE], options));

    expect(screen.getByText("corrigé ensuite")).toBeTruthy();
    expect(screen.queryByText(MOTIF)).toBeNull();
    await userEvent.click(bouton());
    expect(screen.getByText(MOTIF)).toBeTruthy();
  });

  // Bugs attrapés : pavé rouge pendant que l'agent corrige ; échec final resté caché.
  it("replie un refus tant que le tour court, le déplie si le tour finit sans correction", () => {
    const { rerender } = render(message([REFUS], [REFUS], { tourFini: false }));
    expect(screen.getByText("refusé")).toBeTruthy();
    expect(screen.queryByText(MOTIF)).toBeNull();

    rerender(message([REFUS], [REFUS], { tourFini: true }));

    expect(screen.getByText(MOTIF)).toBeTruthy();
  });

  // Bug attrapé : un refus définitif ne peut pas être replié.
  it("laisse replier un refus définitif", async () => {
    render(message([REFUS], [REFUS], { tourFini: true }));

    await userEvent.click(bouton());

    expect(screen.queryByText(MOTIF)).toBeNull();
    expect(screen.getByText("refusé")).toBeTruthy();
  });

  // Bug attrapé : le motif lu par l'utilisateur se referme sous ses yeux quand l'agent réussit.
  it("garde un motif déplié à la main quand l'agent corrige", async () => {
    const { rerender } = render(message([REFUS], [REFUS], { tourFini: false }));
    await userEvent.click(bouton());

    rerender(message([REFUS], [REFUS, REUSSITE], { tourFini: false }));

    expect(screen.getByText("corrigé ensuite")).toBeTruthy();
    expect(screen.getByText(MOTIF)).toBeTruthy();
  });

  // Bug attrapé : le refus de l'utilisateur est traité comme une erreur en cours de correction.
  it("garde visible le refus de l'utilisateur sur une carte pendant le tour", () => {
    const carte = appel("e1", "enregistrer", true);
    render(
      message([carte], [carte], {
        tourFini: false,
        enregistrements: {
          e1: {
            objet: "source",
            nature: "ajout",
            carte: true,
            avant: null,
            apres: null,
            cle: "",
            empreinte: "",
            libelle: "ventes",
            etat: "refuse",
          },
        },
      }),
    );

    expect(screen.getByText(MOTIF)).toBeTruthy();
  });
});

describe("motif d'un appel mal formé", () => {
  const ERREUR =
    "Error invoking tool 'composer_support' with kwargs {'titre': 'Ventes', 'conclusion': ['Agir.']} " +
    "with error:\n sections.0.titre: Field required\n Please fix the error and try again.";

  // Bug attrapé : l'erreur recopie tout le support envoyé, des milliers de caractères.
  it.each([
    ["dans la sortie de l'outil", { output: { content: ERREUR } }],
    ["dans l'erreur du flux", { output: null, error: ERREUR }],
  ])("garde le détail sans recopier l'appel, reçu %s", (_cas, recu) => {
    const etape = etapeDeAppel({
      callId: "s1",
      name: "composer_support",
      status: "error",
      ...recu,
    });

    expect(etape.motif).toBe("Appel mal formé : sections.0.titre: Field required");
  });
});
