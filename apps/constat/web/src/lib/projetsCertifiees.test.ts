import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";

// Spec 30 (client) : les trois actions du graphe `projet`. `lib/projets.ts` gagne
// `certifierRequete(projet, analyse, question)`, `retirerCertification(projet, analyse)` et
// `relancerRequetes(projet)`. Chargées à l'exécution : tant qu'une fonction manque, son test
// échoue, pas la compilation.

interface ModuleClient {
  certifierRequete: (projet: string, analyse: string, question: string) => Promise<unknown>;
  retirerCertification: (projet: string, analyse: string) => Promise<unknown>;
  relancerRequetes: (projet: string) => Promise<unknown>;
}

const client = () => projets as unknown as Partial<ModuleClient> as ModuleClient;

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  projets.definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => projets.definirClient(undefined));

describe("requêtes certifiées (spec 30)", () => {
  it("envoie projet, analyse et question à certifier_requete et rend la requête écrite", async () => {
    const requete = { id: "ca-par-ville", question: "CA par ville", sql: "SELECT 1", tables: [] };
    const wait = clientSimule({ ok: true, erreur: null, resultat: requete });

    await expect(
      client().certifierRequete("ventes", "ca-par-ville", "CA par ville"),
    ).resolves.toEqual(requete);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: {
        action: "certifier_requete",
        projet: "ventes",
        analyse: "ca-par-ville",
        question: "CA par ville",
      },
    });
  });

  it("convertit un refus en erreur qui porte la raison du serveur", async () => {
    clientSimule({ ok: false, erreur: "Analyse périmée : ca-par-ville.", resultat: null });

    await expect(client().certifierRequete("ventes", "ca-par-ville", "CA")).rejects.toThrow(
      /périmée/,
    );
  });

  it("appelle retirer_certification avec le projet et l'analyse", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: null });

    await client().retirerCertification("ventes", "ca-par-ville");

    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "retirer_certification", projet: "ventes", analyse: "ca-par-ville" },
    });
  });

  it("appelle relancer_requetes avec le projet et rend les états relancés", async () => {
    const relancees = [{ id: "ca-par-ville", etat: "a_jour" }];
    const wait = clientSimule({ ok: true, erreur: null, resultat: relancees });

    await expect(client().relancerRequetes("ventes")).resolves.toEqual(relancees);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "relancer_requetes", projet: "ventes" },
    });
  });
});
