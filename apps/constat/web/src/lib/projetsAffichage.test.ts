import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { choisirFormeAffichage, definirClient, lireAffichage } from "@/lib/projets";

// Spec 109, décision 0036 : un affichage se lit et change de forme pendant une réponse, donc hors
// de la file des runs.

const { wait } = vi.hoisted(() => ({ wait: vi.fn() }));
vi.mock("@langchain/langgraph-sdk", () => ({
  Client: class {
    runs = { wait };
  },
}));

const AFFICHAGE = {
  id: "ca-par-mois-0123456789ab",
  analyse: "ca-par-mois",
  libelle: "CA par mois",
  graphique: { composition: "courbe", candidates: ["courbe", "tableau"], donnees: {} },
  polarite: null,
  colonnes: ["mois", "ca"],
  lignes: [["2026-01", "10"]],
};
const requete = vi.fn();
const repondre = (resultat: unknown) =>
  requete.mockImplementation(() =>
    Promise.resolve(new Response(JSON.stringify({ ok: true, erreur: null, resultat }))),
  );
const demandes = () =>
  requete.mock.calls.map(([adresse, init]) => ({
    route: String(adresse).split("/constat/projet/")[1],
    demande: JSON.parse((init as RequestInit).body as string) as unknown,
  }));

beforeEach(() => {
  definirClient(undefined);
  wait.mockReset();
  requete.mockReset();
  vi.stubGlobal("fetch", requete);
});
afterEach(() => {
  definirClient(undefined);
  vi.unstubAllGlobals();
});

describe("affichages de la conversation (spec 109)", () => {
  // Bug attrapé : la carte attend la fin de la réponse, ou la forme choisie part par la file.
  it("lit un affichage et change sa forme sans lancer de run", async () => {
    repondre({ affichage: AFFICHAGE });

    await expect(lireAffichage("ventes", AFFICHAGE.id)).resolves.toEqual(AFFICHAGE);
    await expect(choisirFormeAffichage("ventes", AFFICHAGE.id, "tableau")).resolves.toEqual(
      AFFICHAGE,
    );

    expect(demandes()).toEqual([
      {
        route: "lecture",
        demande: { action: "lire_affichage", projet: "ventes", affichage: AFFICHAGE.id },
      },
      {
        route: "geste",
        demande: {
          action: "forme_affichage",
          projet: "ventes",
          affichage: AFFICHAGE.id,
          forme: "tableau",
        },
      },
    ]);
    expect(wait).not.toHaveBeenCalled();
  });

  // Bug attrapé : une réponse incomplète passe et fait planter toute la conversation.
  it.each([
    ["vide", null],
    ["sans affichage", {}],
    ["sans graphique", { affichage: { ...AFFICHAGE, graphique: null } }],
    ["sans formes possibles", { affichage: { ...AFFICHAGE, graphique: { donnees: {} } } }],
    ["sans lignes", { affichage: { ...AFFICHAGE, lignes: undefined } }],
  ])("refuse une réponse %s", async (_cas, resultat) => {
    repondre(resultat);

    await expect(lireAffichage("ventes", AFFICHAGE.id)).rejects.toThrow(/Réponse inattendue/);
  });
});
