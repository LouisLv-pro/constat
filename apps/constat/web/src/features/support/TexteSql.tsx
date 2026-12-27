import { Fragment, useMemo } from "react";
import { classes } from "@/lib/ui";
import { formaterSql, formaterSqlImbrique, type JetonSql } from "./formatSql";

const TEINTES: Record<JetonSql["type"], string | null> = {
  "mot-cle": "text-violet-deep",
  nombre: "text-link-deep",
  texte: null,
};

/**
 * SQL mis en forme pour la lecture (spec 65) : une clause par ligne, mots-clés et nombres teintés,
 * retour à la ligne automatique. `imbrique` découpe aussi sous-requêtes et CTE (spec 95).
 */
export function TexteSql({
  sql,
  imbrique = false,
  className,
}: {
  sql: string;
  imbrique?: boolean;
  className?: string;
}) {
  const lignes = useMemo(
    () => (imbrique ? formaterSqlImbrique(sql) : formaterSql(sql)),
    [sql, imbrique],
  );
  return (
    <pre
      className={classes(
        "font-mono text-code whitespace-pre-wrap wrap-break-word text-body",
        className,
      )}
    >
      {lignes.map((ligne, i) => (
        <Fragment key={i}>
          {i > 0 ? "\n" : null}
          {ligne.map((jeton, j) => {
            const teinte = TEINTES[jeton.type];
            return teinte ? (
              <span key={j} className={teinte}>
                {jeton.texte}
              </span>
            ) : (
              <Fragment key={j}>{jeton.texte}</Fragment>
            );
          })}
        </Fragment>
      ))}
    </pre>
  );
}
