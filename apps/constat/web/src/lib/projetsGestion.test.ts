import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";

// Spec 46 (client du graphe `projet`) : `lib/projets.ts` gagne `renommerProjet`,
// `definirEtatProjet`, `supprimerProjet`, et l'option `inclureArchives` sur `listerProjets`.
// Chargées par transtypage du module : tant qu'une fonction manque, son test échoue, pas la compilation.

interface ModuleClientProjets {
  renommerProjet: (projet: string, nom: string) => Promise<projets.FicheProjet>;
  definirEtatProjet: (
    projet: string,
    etat: { epingle?: boolean; archive?: boolean },
  ) => Promise<projets.FicheProjet>;
  supprimerProjet: (projet: string, confirmation: string) => Promise<null>;
  listerProjets: (options?: { inclureArchives?: boolean }) => Promise<projets.FicheProjet[]>;
}

const client = () => projets as unknown as Partial<ModuleClientProjets> as ModuleClientProjets;

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  projets.definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => projets.definirClient(undefined));

describe("gestion des projets côté client (spec 46)", () => {
  // Bug attrapé : le nom d'action ou les clés d'entrée ne correspondent pas à `renommer_projet`.
  it("renommerProjet appelle renommer_projet et rend la fiche mise à jour", async () => {
    const fiche = { id: "ventes", nom: "Ventes T3", cree_le: "2026-11-13T10:00:00Z" };
    const wait = clientSimule({ ok: true, erreur: null, resultat: fiche });

    await expect(client().renommerProjet("ventes", "Ventes T3")).resolves.toEqual(fiche);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "renommer_projet", projet: "ventes", nom: "Ventes T3" },
    });
  });

  // Bug attrapé : `definirEtatProjet` n'envoie pas `epingle` ou `archive` à `definir_etat_projet`.
  it("definirEtatProjet appelle definir_etat_projet avec les champs demandés", async () => {
    const fiche = { id: "ventes", nom: "Ventes", cree_le: "2026-11-13T10:00:00Z" };
    const wait = clientSimule({ ok: true, erreur: null, resultat: fiche });

    await client().definirEtatProjet("ventes", { epingle: true });
    await client().definirEtatProjet("ventes", { archive: true });

    const entrees = wait.mock.calls.map((appel) => appel[2].input);
    expect(entrees).toEqual([
      { action: "definir_etat_projet", projet: "ventes", epingle: true },
      { action: "definir_etat_projet", projet: "ventes", archive: true },
    ]);
  });

  // Bug attrapé : `supprimerProjet` omet la confirmation ou avale le refus du serveur.
  it("supprimerProjet appelle supprimer_projet avec la confirmation et propage un refus", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: null });

    await expect(client().supprimerProjet("ventes", "Ventes")).resolves.toBeNull();
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "supprimer_projet", projet: "ventes", confirmation: "Ventes" },
    });

    clientSimule({
      ok: false,
      erreur: "La confirmation ne correspond pas au nom du projet.",
      resultat: null,
    });
    await expect(client().supprimerProjet("ventes", "Autre")).rejects.toThrow(/confirmation/i);
  });

  // Bug attrapé : le filtre « Archivés » ne peut pas demander les projets archivés au graphe `projet`.
  it("listerProjets passe inclure_archives: true quand demandé", async () => {
    const fiches = [{ id: "ventes", nom: "Ventes", cree_le: "2026-11-13T10:00:00Z" }];
    const wait = clientSimule({ ok: true, erreur: null, resultat: fiches });

    await expect(client().listerProjets({ inclureArchives: true })).resolves.toEqual(fiches);
    expect(wait).toHaveBeenCalledWith(null, "projet", {
      input: { action: "lister", inclure_archives: true },
    });
  });
});
