// Complétion de `@` dans la saisie (spec 17) : fonctions pures, sans React.

export interface DocumentMentionnable {
  id: string;
  titre: string;
}

/** Minuscules sans accent : la recherche ne les distingue pas. */
function normaliser(texte: string): string {
  return texte.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
}

/** Début du mot qui se termine au curseur, ou -1 s'il ne commence pas par `@`. */
function debutMention(texte: string, curseur: number): number {
  let debut = curseur;
  while (debut > 0 && !/\s/.test(texte[debut - 1] ?? "")) debut -= 1;
  return texte[debut] === "@" && debut < curseur ? debut : -1;
}

/** Suite tapée après `@` si le curseur termine un mot qui commence par `@`, sinon `null`. */
export function motEnCours(texte: string, curseur: number): string | null {
  const debut = debutMention(texte, curseur);
  return debut === -1 ? null : texte.slice(debut + 1, curseur);
}

/** Documents dont le titre ou l'id contient la suite. */
export function filtrerDocuments<D extends DocumentMentionnable>(
  documents: D[],
  suite: string,
): D[] {
  const cherche = normaliser(suite);
  if (!cherche) return documents;
  return documents.filter((d) =>
    [d.titre, d.id].some((texte) => normaliser(texte).includes(cherche)),
  );
}

/** Remplace le mot en cours par `@id` ; le curseur se place juste après. */
export function insererMention(
  texte: string,
  curseur: number,
  id: string,
): { texte: string; curseur: number } {
  const debut = debutMention(texte, curseur);
  const de = debut === -1 ? curseur : debut;
  const mention = `@${id}`;
  return {
    texte: texte.slice(0, de) + mention + texte.slice(curseur),
    curseur: de + mention.length,
  };
}
