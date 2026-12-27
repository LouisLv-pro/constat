// Spec 15 et 47 : édition des textes d'un support. Logique pure de la liste des champs : libellés,
// groupes, textes changés, confirmation de sortie. Le clic dans la diapositive et le compteur
// (spec 55) passent par `features/visionneuse/textes.ts`.

export interface TexteEditable {
  chemin: string;
  texte: string;
}

const CHAMPS_DIAPOSITIVE: Record<string, string> = {
  titre: "titre",
  sous_titre: "sous-titre",
  commentaire: "commentaire",
  mesure: "mesure",
};

/** Libellé lisible d'un champ d'édition tiré de son chemin technique (spec 47). */
export function libelleChamp(chemin: string): string {
  if (chemin === "titre") return "Titre du support";
  if (chemin === "sous_titre") return "Sous-titre du support";

  const diapo = /^sections\[(\d+)\]\.diapositives\[(\d+)\]\.(.+)$/.exec(chemin);
  if (diapo) {
    const section = Number(diapo[1]);
    const numero = Number(diapo[2]) + 1;
    const brut = diapo[3] ?? "";
    const element = /^(points|encadres)\[(\d+)\]$/.exec(brut);
    const champ = element
      ? `${element[1] === "points" ? "point" : "encadré"} ${Number(element[2]) + 1}`
      : (CHAMPS_DIAPOSITIVE[brut] ?? brut.replace(/_/g, "-"));
    if (section === 0) return `Diapositive ${numero} : ${champ}`;
    return `Section ${section + 1}, diapositive ${numero} : ${champ}`;
  }

  const sectionTitre = /^sections\[(\d+)\]\.titre$/.exec(chemin);
  if (sectionTitre) return `Section ${Number(sectionTitre[1]) + 1} : titre`;

  const conclusion = /^conclusion\[(\d+)\]$/.exec(chemin);
  if (conclusion) return `Conclusion, action ${Number(conclusion[1]) + 1}`;

  return chemin;
}

/** Vrai s'il reste au moins une saisie non publiée différente de l'original (spec 47). */
export function doitConfirmerSortieEdition(
  originaux: TexteEditable[],
  saisies: TexteEditable[],
): boolean {
  return modificationsChangees(originaux, saisies).length > 0;
}

/** Titre du groupe d'un texte dans la liste : le support, une diapositive ou la conclusion. */
export function groupeDuTexte(chemin: string): string {
  const diapo = /^sections\[(\d+)\]\.diapositives\[(\d+)\]\./.exec(chemin);
  if (diapo) return `Section ${Number(diapo[1]) + 1}, diapositive ${Number(diapo[2]) + 1}`;
  const section = /^sections\[(\d+)\]\./.exec(chemin);
  if (section) return `Section ${Number(section[1]) + 1}`;
  if (chemin.startsWith("conclusion[")) return "Conclusion";
  return "Support";
}

/** Les seuls textes dont la saisie diffère de l'original, dans l'ordre de la liste d'origine. */
export function modificationsChangees(
  originaux: TexteEditable[],
  saisis: TexteEditable[],
): TexteEditable[] {
  const parChemin = new Map(saisis.map((s) => [s.chemin, s.texte]));
  const modifications: TexteEditable[] = [];
  for (const { chemin, texte } of originaux) {
    const saisi = parChemin.get(chemin);
    if (saisi !== undefined && saisi !== texte) modifications.push({ chemin, texte: saisi });
  }
  return modifications;
}
