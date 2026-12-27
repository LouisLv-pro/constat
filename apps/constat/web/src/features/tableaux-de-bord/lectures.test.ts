import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { estGeste, estLecture } from "@/lib/lecture";
import {
  changerGrilleTableau,
  definirClient,
  definirMemoire,
  lireTableauDeBord,
  listerVersionsTableau,
  retablirTableau,
  supprimerTableau,
} from "@/lib/projets";
import { tableau } from "./harnaisTableaux";

// Spec 112, décision 0037 : filtrer marche pendant une réponse de l'agent. Sans client injecté, une
// lecture va à la route ; le reste attend la file des runs.

const { wait } = vi.hoisted(() => ({ wait: vi.fn() }));
vi.mock("@langchain/langgraph-sdk", () => ({
  Client: class {
    runs = { wait };
  },
}));
const requete = vi.fn();
const reponse = (status: number, resultat: unknown) =>
  new Response(JSON.stringify({ ok: true, erreur: null, resultat }), { status });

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

describe("lectures d'un tableau de bord", () => {
  // Bug attrapé : un clic sur un filtre attend la fin du tour de l'agent.
  it("lit le tableau et ses versions par la route, sans lancer de run", async () => {
    const lu = tableau();
    requete.mockResolvedValueOnce(reponse(200, { tableau_de_bord: lu }));
    const filtres = { f1: { valeurs: ["Lyon"] } };
    await expect(lireTableauDeBord("ventes", "tb-1", { onglet: "o2", filtres })).resolves.toEqual(
      lu,
    );
    const [adresse, init] = requete.mock.calls[0] as [string, RequestInit];
    expect(adresse).toMatch(/\/constat\/projet\/lecture$/);
    expect(JSON.parse(init.body as string)).toEqual({
      action: "lire_tableau_de_bord",
      projet: "ventes",
      tableau: "tb-1",
      onglet: "o2",
      filtres,
    });

    requete.mockResolvedValueOnce(reponse(200, []));
    await expect(listerVersionsTableau("ventes", "tb-1")).resolves.toEqual([]);
    expect(wait).not.toHaveBeenCalled();
  });

  // Bug attrapé : une source redéposée pendant la lecture (409) laisse le tableau en erreur.
  it("repasse par la file quand la route refuse", async () => {
    requete.mockResolvedValue(new Response("conflit", { status: 409 }));
    wait.mockResolvedValue({ ok: true, erreur: null, resultat: { tableau_de_bord: tableau() } });

    await expect(lireTableauDeBord("ventes", "tb-1")).resolves.toMatchObject({ id: "ventes" });
    expect(wait).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : une mise en page retenue par un tour de l'agent gèle les filtres et les onglets jusqu'à
  // la fin de ce tour.
  it("filtre sans attendre une mise en page, un rétablissement ou une suppression en file", async () => {
    wait.mockReturnValue(new Promise(() => {}));
    void changerGrilleTableau("ventes", "tb-1", "o1", "dense");
    void retablirTableau("ventes", "tb-1", 1);
    void supprimerTableau("ventes", "tb-2");
    expect(wait).toHaveBeenCalledTimes(3);
    requete.mockResolvedValue(reponse(200, { tableau_de_bord: tableau() }));

    const filtres = { f1: { valeurs: ["Lyon"] } };
    await expect(lireTableauDeBord("ventes", "tb-1", { filtres })).resolves.toMatchObject({
      id: "ventes",
    });
  });

  describe("quand les choix vont plus vite que le calcul", () => {
    const villes = (...valeurs: string[]) => ({ filtres: { f1: { valeurs } } });
    const envoyes = () =>
      requete.mock.calls.map(([, init]) => {
        const { filtres } = JSON.parse((init as RequestInit).body as string) as {
          filtres?: { f1: { valeurs: string[] } };
        };
        return filtres?.f1.valeurs;
      });
    const apres = () => new Promise((r) => setTimeout(r, 0));
    let repondre: ((r: Response) => void)[] = [];
    beforeEach(() => {
      repondre = [];
      requete.mockImplementation(() => new Promise((r) => repondre.push(r)));
    });

    // Bugs attrapés : six cases cochées d'affilée lancent six calculs, et la dernière attend les cinq
    // autres ; ou celle qui attend est la première, et le dernier choix se perd.
    it("n'a qu'une lecture en vol par tableau, et seule la dernière demande attend", async () => {
      const premiere = lireTableauDeBord("ventes", "tb-1", villes("Lyon"));
      await apres();
      const remplacee = lireTableauDeBord("ventes", "tb-1", villes("Lyon", "Paris"));
      const oubliee = expect(remplacee).rejects.toThrow(/plus récente/);
      await apres();
      const derniere = lireTableauDeBord("ventes", "tb-1", villes("Paris"));
      const autre = lireTableauDeBord("ventes", "tb-2", villes("Nîmes"));
      await apres();
      expect(envoyes()).toEqual([["Lyon"], ["Nîmes"]]);

      repondre[0]?.(reponse(200, { tableau_de_bord: tableau({ version: 1 }) }));
      await expect(premiere).resolves.toMatchObject({ version: 1 });
      await oubliee;
      await apres();
      expect(envoyes()).toEqual([["Lyon"], ["Nîmes"], ["Paris"]]);

      repondre[2]?.(reponse(200, { tableau_de_bord: tableau({ version: 2 }) }));
      await expect(derniere).resolves.toMatchObject({ version: 2 });
      repondre[1]?.(reponse(200, { tableau_de_bord: tableau() }));
      await autre;
    });

    // Bug attrapé : une lecture que la route refuse (409) attend la fin du tour dans la file, et le
    // tableau n'obéit plus à aucun filtre jusque-là.
    it("n'attend pas une lecture repassée par la file, mais bien une écriture", async () => {
      wait.mockReturnValue(new Promise(() => {}));
      void lireTableauDeBord("ventes", "tb-1", villes("Lyon"));
      await apres();
      repondre[0]?.(new Response("conflit", { status: 409 }));
      await apres();
      expect(wait).toHaveBeenCalledTimes(1);

      const suivante = lireTableauDeBord("ventes", "tb-1", villes("Paris"));
      await apres();
      repondre[1]?.(reponse(200, { tableau_de_bord: tableau() }));
      await expect(suivante).resolves.toMatchObject({ id: "ventes" });

      void definirMemoire("ventes", "Une note");
      void lireTableauDeBord("ventes", "tb-1", villes("Nîmes"));
      await apres();
      expect(envoyes()).toEqual([["Lyon"], ["Paris"]]);
    });
  });

  // Bug attrapé : supprimer, rétablir ou changer une grille hors de la file, pendant que l'agent écrit
  // le même tableau.
  it("range hors de la file, et n'y écrit aucune définition", () => {
    expect(estLecture({ action: "lire_trames" })).toBe(true);
    expect(estGeste({ action: "etat_tableau_de_bord", archive: true })).toBe(true);
    for (const verbe of ["supprimer", "retablir", "grille"]) {
      const demande = { action: `${verbe}_tableau_de_bord` };
      expect([estLecture(demande), estGeste(demande)]).toEqual([false, false]);
    }
  });
});
