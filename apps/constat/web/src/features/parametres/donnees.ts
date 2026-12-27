// Logique pure de la rubrique « Données » : ce que l'utilisateur a modifié, complétude affichée.
import type { ColonneContrat, Contrat, Relation } from "@/lib/projets";

const CHAMPS_ENTETE = [
  "titre",
  "description",
  "grain",
  "proprietaire",
  "origine",
  "fraicheur",
] as const;

const CHAMPS_COLONNE = [
  "libelle",
  "description",
  "role",
  "unite",
  "agregation",
  "sensible",
  "additivite",
  "non_additive_sur",
] as const satisfies readonly (keyof ColonneContrat)[];

// Forme large : seuls les champs comparés comptent, les rôles peuvent être de simples textes.
type ColonneComparee = Omit<ColonneContrat, "role" | "agregation"> & {
  role: string;
  agregation: string;
};
type ContratCompare = Omit<Contrat, "colonnes"> & { colonnes: ColonneComparee[] };

/** Champs différents entre deux contrats : l'en-tête, puis chaque colonne dans l'ordre. */
export function champsModifies(avant: ContratCompare, apres: ContratCompare): string[] {
  const liste: string[] = CHAMPS_ENTETE.filter((champ) => avant[champ] !== apres[champ]);
  if ((avant.cle ?? []).join("\n") !== (apres.cle ?? []).join("\n")) liste.push("cle");
  for (const colonne of apres.colonnes) {
    const ancienne = avant.colonnes.find((c) => c.nom === colonne.nom);
    for (const champ of CHAMPS_COLONNE) {
      if (!ancienne || ancienne[champ] !== colonne[champ]) {
        liste.push(`colonnes.${colonne.nom}.${champ}`);
      }
    }
  }
  return liste;
}

/** Complétude (0 à 1) en pourcentage arrondi : « 67 % ». */
export function libelleCompletude(completude: number): string {
  return `${Math.round(completude * 100)} %`;
}

/** Relations qui touchent une table, avec le statut voulu. */
export function relationsDeTable(
  relations: Relation[],
  table: string,
  statut: Relation["statut"],
): Relation[] {
  return relations.filter(
    (r) => r.statut === statut && (r.de.split(".")[0] === table || r.vers.split(".")[0] === table),
  );
}

/** Même relation (mêmes extrémités), quel que soit son statut. */
export function memeRelation(a: Relation, b: Relation): boolean {
  return a.de === b.de && a.vers === b.vers;
}
