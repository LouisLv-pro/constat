// Mise en forme d'affichage d'une requête SQL (spec 65). Fonction pure, sans analyseur complet :
// une requête que l'on ne sait pas découper sûrement est rendue telle quelle, sur une ligne.
// Le SQL enregistré ne change jamais : ceci ne sert qu'à l'affichage.

export interface JetonSql {
  type: "mot-cle" | "nombre" | "texte";
  texte: string;
}

export type LigneSql = JetonSql[];

const MOTS_CLES = new Set([
  "ALL",
  "AND",
  "AS",
  "ASC",
  "BETWEEN",
  "BY",
  "CASE",
  "CAST",
  "CROSS",
  "DESC",
  "DISTINCT",
  "ELSE",
  "END",
  "EXCEPT",
  "EXISTS",
  "FALSE",
  "FILTER",
  "FROM",
  "FULL",
  "GROUP",
  "HAVING",
  "ILIKE",
  "IN",
  "INNER",
  "INTERSECT",
  "IS",
  "JOIN",
  "LEFT",
  "LIKE",
  "LIMIT",
  "NOT",
  "NULL",
  "NULLS",
  "OFFSET",
  "ON",
  "OR",
  "ORDER",
  "OUTER",
  "OVER",
  "PARTITION",
  "RIGHT",
  "SELECT",
  "THEN",
  "TRUE",
  "UNION",
  "USING",
  "WHEN",
  "WHERE",
  "WITH",
]);

/** Mots qui, à la profondeur 0, ouvrent une nouvelle ligne (GROUP et ORDER suivis de BY). */
const CLAUSES = new Set(["FROM", "WHERE", "GROUP", "HAVING", "ORDER", "LIMIT"]);

const RE_CLAUSE_DANS_TEXTE = /\b(SELECT|FROM|WHERE|GROUP|HAVING|ORDER|LIMIT|WITH|UNION)\b/i;

type Genre = "chaine" | "commentaire" | "espace" | "nombre" | "mot" | "autre";

interface Brut {
  genre: Genre;
  texte: string;
}

const RE_JETON =
  /('(?:[^']|'')*'|"(?:[^"]|"")*")|(--[^\n]*|\/\*[\s\S]*?\*\/)|(\s+)|(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|([\p{L}_][\p{L}\p{N}_$]*)|([\s\S])/gu;

function decouper(sql: string): Brut[] {
  const bruts: Brut[] = [];
  for (const m of sql.matchAll(RE_JETON)) {
    const genre: Genre = m[1]
      ? "chaine"
      : m[2]
        ? "commentaire"
        : m[3]
          ? "espace"
          : m[4]
            ? "nombre"
            : m[5]
              ? "mot"
              : "autre";
    bruts.push({ genre, texte: m[0] });
  }
  return bruts;
}

function jeton(brut: Brut): JetonSql {
  if (brut.genre === "nombre") return { type: "nombre", texte: brut.texte };
  if (brut.genre === "mot" && MOTS_CLES.has(brut.texte.toUpperCase())) {
    return { type: "mot-cle", texte: brut.texte };
  }
  return { type: "texte", texte: brut.texte };
}

/** Jetons typés de la requête entière, sur une seule ligne : texte identique au SQL reçu. */
function telleQuelle(bruts: Brut[]): LigneSql[] {
  return [bruts.map(jeton)];
}

function decoupable(bruts: Brut[]): boolean {
  const significatifs = bruts.filter((b) => b.genre !== "espace");
  if (significatifs[0]?.genre !== "mot" || significatifs[0].texte.toUpperCase() !== "SELECT") {
    return false;
  }
  let selects = 0;
  let profondeur = 0;
  for (const b of significatifs) {
    if (b.genre === "commentaire") return false;
    if (b.genre === "chaine" && RE_CLAUSE_DANS_TEXTE.test(b.texte)) return false;
    // Guillemet non fermé : le découpage des chaînes n'est plus sûr.
    if (b.genre === "autre" && (b.texte === "'" || b.texte === '"')) return false;
    if (b.genre === "mot") {
      const mot = b.texte.toUpperCase();
      if (mot === "WITH" || mot === "UNION" || mot === "EXCEPT" || mot === "INTERSECT") {
        return false;
      }
      if (mot === "SELECT") selects += 1;
    }
    if (b.texte === "(") profondeur += 1;
    if (b.texte === ")") profondeur -= 1;
    if (profondeur < 0) return false;
  }
  return selects === 1 && profondeur === 0;
}

function prochainMot(bruts: Brut[], depuis: number): string | null {
  for (let i = depuis; i < bruts.length; i += 1) {
    const b = bruts[i];
    if (!b || b.genre === "espace") continue;
    return b.genre === "mot" ? b.texte.toUpperCase() : null;
  }
  return null;
}

function sansEspaces(s: string): string {
  return s.replace(/\s+/g, "");
}

/**
 * Découpe une requête en lignes de jetons : une clause de premier niveau par ligne, une colonne
 * par ligne dans le `SELECT`. Une requête non découpable (sous-requête, CTE, chaîne contenant un
 * mot-clé, commentaire) donne une seule ligne dont le texte vaut exactement le SQL reçu.
 */
export function formaterSql(sql: string): LigneSql[] {
  const bruts = decouper(sql);
  if (!decoupable(bruts)) return telleQuelle(bruts);

  const lignes: LigneSql[] = [];
  let courante: LigneSql = [];
  let profondeur = 0;
  let dansSelect = true;

  const nouvelleLigne = (retrait: string) => {
    while (courante.length > 0 && courante.at(-1)?.texte === " ") courante.pop();
    if (courante.length > 0) lignes.push(courante);
    courante = retrait ? [{ type: "texte", texte: retrait }] : [];
  };

  let precedent: Brut | null = null;

  bruts.forEach((b, i) => {
    if (b.genre === "espace") {
      // Espaces réduits à un seul, et aucun en début de ligne.
      const derniere = courante.at(-1);
      if (derniere && derniere.texte.trim() !== "") courante.push({ type: "texte", texte: " " });
      return;
    }
    if (b.texte === "(") profondeur += 1;
    if (b.texte === ")") profondeur -= 1;

    // `t.limit` (nom qualifié) et `IS DISTINCT FROM` n'ouvrent pas de clause.
    const apresPointOuDistinct =
      precedent !== null &&
      (precedent.texte === "." || precedent.texte.toUpperCase() === "DISTINCT");
    precedent = b;

    if (profondeur === 0 && b.genre === "mot" && !apresPointOuDistinct) {
      const mot = b.texte.toUpperCase();
      const estClause =
        CLAUSES.has(mot) &&
        (mot !== "GROUP" && mot !== "ORDER" ? true : prochainMot(bruts, i + 1) === "BY");
      if (estClause) {
        dansSelect = false;
        nouvelleLigne("");
      }
    }

    courante.push(jeton(b));

    if (dansSelect && profondeur === 0 && b.texte === ",") nouvelleLigne("  ");
  });
  nouvelleLigne("");

  // Filet : la mise en forme ne doit rien perdre ni réordonner.
  const rendu = lignes.map((l) => l.map((j) => j.texte).join("")).join(" ");
  if (sansEspaces(rendu) !== sansEspaces(sql)) return telleQuelle(bruts);
  return lignes;
}

const OPERATIONS = new Set(["UNION", "EXCEPT", "INTERSECT"]);
const OUVRANTS = new Set(["(", "[", "{"]);
const FERMANTS = new Set([")", "]", "}"]);

/** Guillemets fermés, parenthèses équilibrées, ni commentaire ni chaîne `$$…$$`. */
function imbriqueSur(bruts: Brut[]): boolean {
  let profondeur = 0;
  for (const b of bruts) {
    if (b.genre === "commentaire") return false;
    if (b.genre === "autre" && ["'", '"', "$"].includes(b.texte)) return false;
    if (OUVRANTS.has(b.texte)) profondeur += 1;
    if (FERMANTS.has(b.texte)) profondeur -= 1;
    if (profondeur < 0) return false;
  }
  const premier = bruts.find((b) => b.genre === "mot")?.texte.toUpperCase();
  return profondeur === 0 && (premier === "SELECT" || premier === "WITH");
}

/** Une parenthèse ouverte : une sous-requête se découpe, le reste (fonction, liste) non. */
interface Niveau {
  requete: boolean;
  retrait: string;
  /** Retrait de la ligne qui a ouvert la parenthèse, repris par la fermante. */
  fermeture: string;
  /** Partie en cours : ses virgules de même niveau ouvrent une ligne. */
  partie: "with" | "select" | "autre";
}

/**
 * Comme `formaterSql`, et découpe aussi sous-requêtes, CTE et unions, en retrait de deux espaces
 * par niveau (spec 95). Une requête imbriquée déjà écrite sur plusieurs lignes, ou que l'on ne
 * sait pas découper sûrement, est rendue telle quelle.
 */
export function formaterSqlImbrique(sql: string): LigneSql[] {
  const simple = formaterSql(sql);
  if (simple.length > 1 || sql.includes("\n")) return simple;
  const bruts = decouper(sql);
  if (!imbriqueSur(bruts)) return simple;

  const lignes: LigneSql[] = [];
  let courante: LigneSql = [];
  let niveau: Niveau = { requete: true, retrait: "", fermeture: "", partie: "autre" };
  const parents: Niveau[] = [];
  let precedent: Brut | null = null;

  const nouvelleLigne = (retrait: string) => {
    while (courante.length > 0 && courante.at(-1)?.texte.trim() === "") courante.pop();
    if (courante.length > 0) lignes.push(courante);
    courante = retrait ? [{ type: "texte", texte: retrait }] : [];
  };

  bruts.forEach((b, i) => {
    if (b.genre === "espace") {
      const derniere = courante.at(-1);
      if (derniere && derniere.texte.trim() !== "") courante.push({ type: "texte", texte: " " });
      return;
    }
    const mot = b.genre === "mot" ? b.texte.toUpperCase() : "";
    // `t.limit` (nom qualifié) et `IS DISTINCT FROM` n'ouvrent pas de clause.
    const clausePossible =
      precedent?.texte !== "." && precedent?.texte.toUpperCase() !== "DISTINCT";
    precedent = b;

    if (OUVRANTS.has(b.texte)) {
      const debut = courante[0]?.texte ?? "";
      const fermeture = debut.trim() === "" ? debut : "";
      courante.push(jeton(b));
      const suivant = prochainMot(bruts, i + 1);
      const requete = b.texte === "(" && (suivant === "SELECT" || suivant === "WITH");
      parents.push(niveau);
      niveau = { requete, retrait: fermeture + "  ", fermeture, partie: "autre" };
      if (requete) nouvelleLigne(niveau.retrait);
      return;
    }
    if (FERMANTS.has(b.texte)) {
      if (niveau.requete) nouvelleLigne(niveau.fermeture);
      niveau = parents.pop() ?? niveau;
      courante.push(jeton(b));
      return;
    }

    if (niveau.requete && mot && clausePossible) {
      const estClause =
        CLAUSES.has(mot) &&
        ((mot !== "GROUP" && mot !== "ORDER") || prochainMot(bruts, i + 1) === "BY");
      if (mot === "SELECT" || estClause || OPERATIONS.has(mot)) {
        nouvelleLigne(niveau.retrait);
        niveau.partie = mot === "SELECT" ? "select" : "autre";
      } else if (mot === "WITH") {
        niveau.partie = "with";
      }
    }

    courante.push(jeton(b));

    if (b.texte === "," && niveau.requete && niveau.partie !== "autre") {
      nouvelleLigne(niveau.retrait + (niveau.partie === "select" ? "  " : ""));
    }
  });
  nouvelleLigne("");

  // Même filet que `formaterSql` : ne rien perdre ni réordonner.
  const rendu = lignes.map((l) => l.map((j) => j.texte).join("")).join(" ");
  return sansEspaces(rendu) === sansEspaces(sql) ? lignes : simple;
}
