import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";

// Spec 22 (partie E) : au dépôt de plusieurs fichiers, un refus n'arrête pas les suivants, et un
// compte rendu dit, par fichier, « ajouté » ou la raison du refus.
//
// Forme fixée par ces tests (la spec ne la nomme pas) : `deposerSources(projet, fichiers)` dans
// `lib/projets.ts`, qui dépose chaque fichier par `ajouterSource` et rend, dans l'ordre,
// `{ fichier, ajoute, message }` par fichier (`message` : « ajouté » ou la raison du refus).
// Lue par l'espace de noms : tant qu'elle manque, chaque test échoue, pas la compilation.

interface CompteRenduDepot {
  fichier: string;
  ajoute: boolean;
  message: string;
}

type DeposerSources = (projet: string, fichiers: File[]) => Promise<CompteRenduDepot[]>;

function deposerSources(projet: string, fichiers: File[]): Promise<CompteRenduDepot[]> {
  const fonction = (projets as unknown as Record<string, unknown>).deposerSources;
  expect(fonction, "lib/projets.ts doit exporter deposerSources").toBeTypeOf("function");
  return (fonction as DeposerSources)(projet, fichiers);
}

const PROFIL = { table: "t", fichier: "t.csv", lignes: 1, colonnes: [] };
const REFUS = "Fichier illisible comme tableau CSV.";

function fichier(nom: string): File {
  return new File(["ville,ca\nParis,420\n"], nom, { type: "text/csv" });
}

/** Client simulé : une réponse du graphe `projet` par appel, dans l'ordre. */
function clientSimule(...sorties: unknown[]) {
  const wait = vi.fn();
  for (const sortie of sorties) wait.mockResolvedValueOnce(sortie);
  projets.definirClient({ runs: { wait } });
  return wait;
}

const ok = { ok: true, erreur: null, resultat: PROFIL };
const refus = { ok: false, erreur: REFUS, resultat: null };

function nomsDeposes(wait: ReturnType<typeof vi.fn>): unknown[] {
  return wait.mock.calls.map(
    (appel) => (appel[2] as { input: { nom_fichier: string } }).input.nom_fichier,
  );
}

afterEach(() => projets.definirClient(undefined));

describe("deposerSources", () => {
  it("dépose le troisième fichier après le refus du deuxième", async () => {
    const wait = clientSimule(ok, refus, ok);

    await deposerSources("ventes", [fichier("a.csv"), fichier("b.csv"), fichier("c.csv")]);

    expect(nomsDeposes(wait)).toEqual(["a.csv", "b.csv", "c.csv"]);
  });

  it("rend un compte rendu par fichier : « ajouté » ou la raison du refus", async () => {
    clientSimule(ok, refus, ok);

    const compteRendu = await deposerSources("ventes", [
      fichier("a.csv"),
      fichier("b.csv"),
      fichier("c.csv"),
    ]);

    expect(compteRendu).toHaveLength(3);
    expect(compteRendu).toMatchObject([
      { fichier: "a.csv", ajoute: true, message: "ajouté" },
      { fichier: "b.csv", ajoute: false, message: REFUS },
      { fichier: "c.csv", ajoute: true, message: "ajouté" },
    ]);
  });

  it("ne lève pas quand tous les fichiers sont refusés", async () => {
    clientSimule(refus, refus);

    const compteRendu = await deposerSources("ventes", [fichier("a.csv"), fichier("b.csv")]);

    expect(compteRendu.map((c) => c.ajoute)).toEqual([false, false]);
  });

  it("rend un compte rendu vide sans rien appeler pour une liste vide", async () => {
    const wait = clientSimule();

    await expect(deposerSources("ventes", [])).resolves.toEqual([]);
    expect(wait).not.toHaveBeenCalled();
  });
});
