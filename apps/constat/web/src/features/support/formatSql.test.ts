import { describe, expect, it } from "vitest";

// Spec 65 : mise en forme d'affichage de la requête SQL, par une fonction pure du front.
//
// Contrat fixé par ces tests (la spec ne nomme pas la fonction) :
// - module `features/support/formatSql.ts` ;
// - `formaterSql(sql: string): LigneSql[]`, avec
//   `type LigneSql = JetonSql[]` et
//   `interface JetonSql { type: "mot-cle" | "nombre" | "texte"; texte: string }` ;
// - une requête découpable : une ligne par clause de premier niveau (`SELECT`, `FROM`, `WHERE`,
//   `GROUP BY`, `HAVING`, `ORDER BY`, `LIMIT`), une colonne par ligne dans le `SELECT` (la
//   première sur la ligne de `SELECT`, la virgule en fin de ligne, retrait libre) ;
// - une requête non découpable (sous-requête, CTE, chaîne contenant un mot-clé) : une seule ligne
//   dont le texte vaut exactement le SQL reçu.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface JetonSql {
  type: "mot-cle" | "nombre" | "texte";
  texte: string;
}
type LigneSql = JetonSql[];

interface ModuleFormatSql {
  formaterSql: (sql: string) => LigneSql[];
}

const CHEMIN = "./formatSql";

async function formaterSql(sql: string): Promise<LigneSql[]> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as ModuleFormatSql;
  return module.formaterSql(sql);
}

function texte(ligne: LigneSql): string {
  return ligne.map((j) => j.texte).join("");
}

function espacesReduits(s: string): string {
  return s.replace(/\s+/g, " ").trim();
}

const SIMPLE =
  "SELECT ville, ROUND(SUM(ca), 2) AS ca FROM ventes WHERE annee = 2025 GROUP BY ville HAVING SUM(ca) > 100 ORDER BY ca DESC LIMIT 5";

describe("formaterSql, requête simple (spec 65)", () => {
  it("met une clause par ligne et une colonne par ligne dans le SELECT", async () => {
    const lignes = await formaterSql(SIMPLE);

    expect(lignes.map((l) => texte(l).trim())).toEqual([
      "SELECT ville,",
      "ROUND(SUM(ca), 2) AS ca",
      "FROM ventes",
      "WHERE annee = 2025",
      "GROUP BY ville",
      "HAVING SUM(ca) > 100",
      "ORDER BY ca DESC",
      "LIMIT 5",
    ]);
  });

  it("ne perd ni ne réordonne aucun caractère de la requête", async () => {
    const lignes = await formaterSql(SIMPLE);

    expect(espacesReduits(lignes.map(texte).join(" "))).toBe(SIMPLE);
  });

  it("marque les mots-clés et les nombres pour les teinter", async () => {
    const jetons = (await formaterSql(SIMPLE)).flat();
    const deType = (type: JetonSql["type"]) =>
      jetons.filter((j) => j.type === type).flatMap((j) => j.texte.trim().split(/\s+/));

    expect(deType("mot-cle")).toEqual(
      expect.arrayContaining(["SELECT", "FROM", "WHERE", "GROUP", "BY", "ORDER", "LIMIT"]),
    );
    expect(deType("nombre")).toEqual(expect.arrayContaining(["2025", "2", "100", "5"]));
    expect(deType("mot-cle")).not.toContain("ventes");
  });
});

describe("formaterSql, requêtes non découpables (spec 65)", () => {
  it("rend une requête avec sous-requête telle quelle, sur une ligne", async () => {
    const sql =
      "SELECT ville FROM ventes WHERE ca > (SELECT AVG(ca) FROM ventes WHERE annee = 2025) ORDER BY ville";

    const lignes = await formaterSql(sql);

    expect(lignes.map(texte)).toEqual([sql]);
  });

  it("rend une requête avec CTE telle quelle, sur une ligne", async () => {
    const sql =
      "WITH t AS (SELECT ville, SUM(ca) AS ca FROM ventes GROUP BY ville) SELECT ville, ca FROM t ORDER BY ca DESC";

    const lignes = await formaterSql(sql);

    expect(lignes.map(texte)).toEqual([sql]);
  });

  it("ne coupe pas sur un mot-clé écrit dans une chaîne ('FROM')", async () => {
    const sql = "SELECT ville FROM ventes WHERE libelle = 'FROM le nord, ORDER BY 2' LIMIT 3";

    const lignes = await formaterSql(sql);

    expect(lignes.map(texte)).toEqual([sql]);
  });
});
