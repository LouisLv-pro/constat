import { describe, expect, it } from "vitest";
import { formaterSql, type LigneSql } from "./formatSql";

// Relecture de la spec 65 : un mot de clause qualifié (`t1.limit`) ou précédé de `DISTINCT`
// (`IS DISTINCT FROM`) n'ouvre pas de nouvelle ligne.

function lignesAffichees(sql: string): string[] {
  return formaterSql(sql).map((l: LigneSql) =>
    l
      .map((j) => j.texte)
      .join("")
      .trim(),
  );
}

describe("formaterSql, faux mots de clause", () => {
  it("ne coupe pas sur IS DISTINCT FROM dans le WHERE", () => {
    expect(lignesAffichees("SELECT a FROM t WHERE x IS DISTINCT FROM y")).toEqual([
      "SELECT a",
      "FROM t",
      "WHERE x IS DISTINCT FROM y",
    ]);
  });

  it("ne coupe pas sur IS DISTINCT FROM dans le SELECT, et garde une colonne par ligne", () => {
    expect(lignesAffichees("SELECT a IS DISTINCT FROM b AS d, c FROM t")).toEqual([
      "SELECT a IS DISTINCT FROM b AS d,",
      "c",
      "FROM t",
    ]);
  });

  it("ne coupe pas sur une colonne qualifiée nommée comme une clause (t1.limit)", () => {
    expect(lignesAffichees("SELECT a FROM t1 WHERE t1.limit > 3")).toEqual([
      "SELECT a",
      "FROM t1",
      "WHERE t1.limit > 3",
    ]);
  });
});
