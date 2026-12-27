import { describe, expect, it } from "vitest";

// Spec 95 : découpage des requêtes imbriquées écrites sur une ligne. Chargé à l'exécution : tant
// que la fonction manque, chaque test échoue, pas la compilation.

interface JetonSql {
  type: "mot-cle" | "nombre" | "texte";
  texte: string;
}
type LigneSql = JetonSql[];

interface ModuleFormatSql {
  formaterSql: (sql: string) => LigneSql[];
  formaterSqlImbrique: (sql: string) => LigneSql[];
}

const CHEMIN = "./formatSql";
const charger = async () => (await import(/* @vite-ignore */ CHEMIN)) as ModuleFormatSql;

const texte = (ligne: LigneSql) => ligne.map((j) => j.texte).join("");
const lignesDe = async (sql: string) => (await charger()).formaterSqlImbrique(sql).map(texte);
const sansEspaces = (s: string) => s.replace(/\s+/g, "");

async function attendre(sql: string, attendu: string[]) {
  const lignes = await lignesDe(sql);
  expect(lignes).toEqual(attendu);
  expect(sansEspaces(lignes.join(""))).toBe(sansEspaces(sql));
}

describe("formaterSqlImbrique (spec 95)", () => {
  // Bug attrapé : la nouvelle fonction change la présentation de la spec 65 (colonnes, clauses).
  it("rend une requête simple comme formaterSql", async () => {
    const { formaterSql, formaterSqlImbrique } = await charger();
    const sql = "SELECT ville, SUM(ca) AS ca FROM ventes WHERE annee = 2025 GROUP BY ville";

    expect(formaterSqlImbrique(sql)).toEqual(formaterSql(sql));
  });

  // Bug attrapé : la CTE reste sur une ligne, ou le corps perd son retrait.
  it("découpe une CTE, son corps en retrait de deux espaces", async () => {
    await attendre(
      "WITH t AS (SELECT ville, SUM(ca) AS ca FROM ventes GROUP BY ville) SELECT ville, ca FROM t ORDER BY ca DESC",
      [
        "WITH t AS (",
        "  SELECT ville,",
        "    SUM(ca) AS ca",
        "  FROM ventes",
        "  GROUP BY ville",
        ")",
        "SELECT ville,",
        "  ca",
        "FROM t",
        "ORDER BY ca DESC",
      ],
    );
  });

  // Bug attrapé : seule la première CTE commence une ligne.
  it("fait commencer une ligne à la CTE suivante", async () => {
    await attendre(
      "WITH t AS (SELECT ville FROM ventes), u AS (SELECT ville FROM t) SELECT ville FROM u",
      [
        "WITH t AS (",
        "  SELECT ville",
        "  FROM ventes",
        "),",
        "u AS (",
        "  SELECT ville",
        "  FROM t",
        ")",
        "SELECT ville",
        "FROM u",
      ],
    );
  });

  // Bug attrapé : UNION ALL coupé en deux, ou EXCEPT et INTERSECT oubliés.
  it.each(["UNION ALL", "EXCEPT", "INTERSECT"])("met %s seul sur sa ligne", async (operateur) => {
    await attendre(`SELECT ville FROM ventes ${operateur} SELECT ville FROM magasins`, [
      "SELECT ville",
      "FROM ventes",
      operateur,
      "SELECT ville",
      "FROM magasins",
    ]);
  });

  // Bug attrapé : parenthèse fermante collée au contenu, ou retrait non refermé avant ORDER BY.
  it("met une sous-requête en retrait, sa parenthèse fermante seule", async () => {
    await attendre(
      "SELECT ville FROM ventes WHERE ca > (SELECT AVG(ca) FROM ventes) ORDER BY ville",
      [
        "SELECT ville",
        "FROM ventes",
        "WHERE ca > (",
        "  SELECT AVG(ca)",
        "  FROM ventes",
        ")",
        "ORDER BY ville",
      ],
    );
  });

  // Bug attrapé : découpage sur les mots seuls, sans distinguer fonction, fenêtre et chaîne.
  it("ne coupe pas sur un mot de clause dans une fonction, une fenêtre ou une chaîne", async () => {
    await attendre(
      "WITH t AS (SELECT extract(year FROM d) AS annee, SUM(ca) OVER (ORDER BY mois) AS cumul, 'FROM' AS origine FROM ventes) SELECT annee FROM t",
      [
        "WITH t AS (",
        "  SELECT extract(year FROM d) AS annee,",
        "    SUM(ca) OVER (ORDER BY mois) AS cumul,",
        "    'FROM' AS origine",
        "  FROM ventes",
        ")",
        "SELECT annee",
        "FROM t",
      ],
    );
  });

  // Bug attrapé : dans une colonne, le contenu et la fermante s'alignent sur la requête, pas la colonne.
  it("met une sous-requête de colonne en retrait de sa colonne", async () => {
    await attendre("SELECT ville, (SELECT MAX(ca) FROM ventes) AS maxi FROM magasins", [
      "SELECT ville,",
      "  (",
      "    SELECT MAX(ca)",
      "    FROM ventes",
      "  ) AS maxi",
      "FROM magasins",
    ]);
  });

  // Bug attrapé : les virgules d'une liste ou d'un struct prises pour des séparateurs de colonnes.
  it("ne coupe pas une liste ni un struct", async () => {
    await attendre("WITH t AS (SELECT [1, 2] AS l, {'k': 1, 'x': 2} AS s) SELECT l FROM t", [
      "WITH t AS (",
      "  SELECT [1, 2] AS l,",
      "    {'k': 1, 'x': 2} AS s",
      ")",
      "SELECT l",
      "FROM t",
    ]);
  });

  // Bug attrapé : une union qui commence par une parenthèse reste sur une ligne.
  it("découpe une union aux branches entre parenthèses", async () => {
    await attendre("(SELECT a FROM t) UNION ALL (SELECT a FROM u)", [
      "(",
      "  SELECT a",
      "  FROM t",
      ")",
      "UNION ALL (",
      "  SELECT a",
      "  FROM u",
      ")",
    ]);
  });

  // Bug attrapé : une mise en page déjà écrite est écrasée, ou une requête douteuse est tronquée
  // ou recomposée (commentaire avalant la suite, guillemet ou parenthèse jamais fermés).
  it.each([
    [
      "déjà sur plusieurs lignes",
      "WITH t AS (\n    SELECT ville FROM ventes\n)\nSELECT ville FROM t",
    ],
    ["avec commentaire", "WITH t AS (SELECT 1) -- total\nSELECT * FROM t"],
    ["au guillemet non fermé", "SELECT a FROM t WHERE b IN (SELECT 'x FROM u)"],
    ["à la parenthèse non fermée", "SELECT a FROM t WHERE b IN (SELECT b FROM u"],
    ["avec une chaîne $$", "SELECT $$select a, b from x$$ AS s FROM (SELECT 1) t"],
    ["à la parenthèse en trop", "SELECT a FROM t) UNION SELECT a FROM u"],
  ])("garde telle quelle une requête imbriquée %s", async (_cas, sql) => {
    expect((await lignesDe(sql)).join("\n")).toBe(sql);
  });
});
