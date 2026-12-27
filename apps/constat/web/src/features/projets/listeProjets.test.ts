import { describe, expect, it } from "vitest";
import type { FicheProjet } from "@/lib/projets";

// Spec 46, « Projets » : logique pure de la liste des projets (filtre dès qu'il y en a plus de 8,
// épinglés en tête, filtre « Archivés », validation de confirmation de suppression).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/projets/listeProjets.ts` :
// - `SEUIL_FILTRE_PROJETS` : 8 ;
// - `afficherFiltreProjets(projets)` : vrai dès que `projets.length > 8` ;
// - `organiserProjets(projets, { filtre?, voirArchives? })` : rend `{ epingles, autres }`. Par
//   défaut (`voirArchives: false`), masque les projets avec `archive === true` ; avec
//   `voirArchives: true`, montre les projets archivés. Filtre sur `nom`, sans casse ni accent ;
// - `confirmationSuppressionValide(nomProjet, saisie)` : vrai uniquement si `saisie === nomProjet`
//   (et nom non vide).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface ProjetListe extends FicheProjet {
  epingle?: boolean;
  archive?: boolean;
}

interface ModuleListeProjets {
  SEUIL_FILTRE_PROJETS: number;
  afficherFiltreProjets: (projets: readonly ProjetListe[]) => boolean;
  organiserProjets: (
    projets: readonly ProjetListe[],
    options?: { filtre?: string; voirArchives?: boolean },
  ) => { epingles: ProjetListe[]; autres: ProjetListe[] };
  confirmationSuppressionValide: (nomProjet: string, saisie: string) => boolean;
}

const CHEMIN = "./listeProjets";

async function charger(): Promise<ModuleListeProjets> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleListeProjets;
}

function projet(
  id: string,
  nom: string,
  jour: number,
  extra: Partial<ProjetListe> = {},
): ProjetListe {
  return {
    id,
    nom,
    cree_le: new Date(Date.UTC(2026, 10, jour)).toISOString(),
    ...extra,
  };
}

describe("afficherFiltreProjets", () => {
  // Bug attrapé : le filtre s'affiche dès 8 projets (erreur `>=` au lieu de `>`) ou n'apparaît jamais.
  it("n'apparaît qu'au-delà de 8 projets", async () => {
    const { SEUIL_FILTRE_PROJETS, afficherFiltreProjets } = await charger();
    const huit = Array.from({ length: 8 }, (_, i) => projet(`p-${i}`, `Projet ${i}`, i + 1));
    const neuf = [...huit, projet("p-8", "Projet 8", 9)];

    expect(SEUIL_FILTRE_PROJETS).toBe(8);
    expect(afficherFiltreProjets([])).toBe(false);
    expect(afficherFiltreProjets(huit)).toBe(false);
    expect(afficherFiltreProjets(neuf)).toBe(true);
  });
});

describe("organiserProjets", () => {
  // Bug attrapé : un projet épinglé n'est pas mis en tête, ou un projet archivé reste dans la liste active.
  it("met les épinglés en tête, masque les archivés par défaut et les montre sous Archivés", async () => {
    const { organiserProjets } = await charger();
    const liste = [
      projet("a", "Ventes", 15),
      projet("b", "Marge", 5, { epingle: true }),
      projet("c", "Ancien", 20, { archive: true }),
    ];

    const actifs = organiserProjets(liste);
    expect(actifs.epingles.map((p) => p.id)).toEqual(["b"]);
    expect(actifs.autres.map((p) => p.id)).toEqual(["a"]);

    const archives = organiserProjets(liste, { voirArchives: true });
    expect([...archives.epingles, ...archives.autres].map((p) => p.id)).toEqual(["c"]);
  });

  // Bug attrapé : le filtre de projets rate les noms avec majuscules ou accents (« ete » vs « Été »).
  it("filtre sur le nom sans casse ni accent", async () => {
    const { organiserProjets } = await charger();
    const liste = [
      projet("1", "Ventes Région Été", 10, { epingle: true }),
      projet("2", "Budget RÉGIONAL", 12),
      projet("3", "Stocks", 14),
    ];

    const filtres = organiserProjets(liste, { filtre: "region" });

    expect(filtres.epingles.map((p) => p.id)).toEqual(["1"]);
    expect(filtres.autres.map((p) => p.id)).toEqual(["2"]);
  });
});

describe("confirmationSuppressionValide", () => {
  // Bug attrapé : le bouton Supprimer s'active sur une saisie insensible à la casse ou sur l'id du projet.
  it("n'accepte que l'égalité exacte avec le nom du projet", async () => {
    const { confirmationSuppressionValide } = await charger();

    expect(confirmationSuppressionValide("Ventes Région 2026", "Ventes Région 2026")).toBe(true);
    expect(confirmationSuppressionValide("Ventes Région 2026", "ventes région 2026")).toBe(false);
    expect(confirmationSuppressionValide("Ventes Région 2026", "ventes-region-2026")).toBe(false);
    expect(confirmationSuppressionValide("Ventes Région 2026", " Ventes Région 2026 ")).toBe(false);
    expect(confirmationSuppressionValide("Ventes Région 2026", "")).toBe(false);
  });
});
