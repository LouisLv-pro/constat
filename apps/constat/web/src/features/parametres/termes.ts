import type { TermeGlossaire } from "@/lib/projets";

/** Un terme en cours d'édition : les listes sont des champs texte. `metrique` est conservé tel quel. */
export interface BrouillonTerme {
  terme: string;
  definition: string;
  synonymes: string;
  formule: string;
  colonnes: string[];
  metrique: string;
}

export function brouillonVide(): BrouillonTerme {
  return { terme: "", definition: "", synonymes: "", formule: "", colonnes: [], metrique: "" };
}

export function enBrouillon(t: TermeGlossaire): BrouillonTerme {
  return {
    terme: t.terme,
    definition: t.definition,
    synonymes: t.synonymes.join(", "),
    formule: t.formule,
    colonnes: [...t.colonnes],
    metrique: t.metrique ?? "",
  };
}

export function enTerme(b: BrouillonTerme): TermeGlossaire {
  const terme: TermeGlossaire = {
    terme: b.terme.trim(),
    definition: b.definition.trim(),
    synonymes: b.synonymes
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
    formule: b.formule.trim(),
    colonnes: [...b.colonnes],
  };
  if (b.metrique) terme.metrique = b.metrique;
  return terme;
}

/** Terme à envoyer au serveur : garde tout champ inconnu du terme d'origine (spec 26, lien `metrique`). */
export function termeEnregistre(original: TermeGlossaire | undefined, b: BrouillonTerme) {
  return { ...original, ...enTerme(b) };
}

/**
 * Rang d'un terme déjà lu dans la liste relue, ou -1 : par son nom. Un ancien glossaire peut porter
 * deux fois le même nom : le contenu départage, pour ne pas toucher à l'autre.
 */
export function rangDuTerme(termes: readonly TermeGlossaire[], lu: TermeGlossaire): number {
  const contenu = JSON.stringify(lu);
  const identique = termes.findIndex((t) => JSON.stringify(t) === contenu);
  return identique >= 0 ? identique : termes.findIndex((t) => t.terme === lu.terme);
}

export function memeBrouillonTerme(a: BrouillonTerme, b: BrouillonTerme): boolean {
  return (
    a.terme === b.terme &&
    a.definition === b.definition &&
    a.synonymes === b.synonymes &&
    a.formule === b.formule &&
    a.metrique === b.metrique &&
    a.colonnes.length === b.colonnes.length &&
    a.colonnes.every((c, i) => c === b.colonnes[i])
  );
}
