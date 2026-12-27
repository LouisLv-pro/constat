// Spec 52 : relecture d'un support, à la demande. Logique pure de l'onglet « Preuves ».
// Une remarque est une information : rien ne s'applique seul.

export type NatureRemarque =
  | "texte_contredit_donnees"
  | "conclusion_non_etayee"
  | "redite"
  | "titre_sans_message"
  | "cause_non_etayee"
  | "ordre"
  | "manque";

export interface RemarqueRelecture {
  chemin: string;
  nature: NatureRemarque;
  texte: string;
}

export interface ResultatRelecture {
  etat: "propose" | "illisible" | "refuse";
  proposition: { remarques: RemarqueRelecture[] } | null;
  rejets: string[];
}

export interface GroupeRemarques {
  cle: string;
  libelle: string;
  remarques: RemarqueRelecture[];
}

export interface CibleEdition {
  chemin: string;
  diapositive: string | null;
}

export const BADGE_RELECTURE = "Remarque du relecteur";

const RE_DIAPOSITIVE = /^(sections\[\d+\]\.diapositives\[\d+\])(?:\.|$)/;
const RE_CLE_DIAPOSITIVE = /^sections\[(\d+)\]\.diapositives\[(\d+)\]$/;

/** Clé de la diapositive d'un chemin, `null` pour un texte du support entier. */
function diapositiveDe(chemin: string): string | null {
  return RE_DIAPOSITIVE.exec(chemin)?.[1] ?? null;
}

/** Range les remarques par diapositive, le reste sous `support`, dans l'ordre d'apparition. */
export function groupesDeRemarques(remarques: RemarqueRelecture[]): GroupeRemarques[] {
  const groupes: GroupeRemarques[] = [];
  const parCle = new Map<string, GroupeRemarques>();
  for (const remarque of remarques) {
    const cle = diapositiveDe(remarque.chemin) ?? "support";
    let groupe = parCle.get(cle);
    if (!groupe) {
      const m = RE_CLE_DIAPOSITIVE.exec(cle);
      const libelle = m
        ? `Section ${Number(m[1]) + 1}, diapositive ${Number(m[2]) + 1}`
        : "Support";
      groupe = { cle, libelle, remarques: [] };
      parCle.set(cle, groupe);
      groupes.push(groupe);
    }
    groupe.remarques.push(remarque);
  }
  return groupes;
}

export function messageRelectureVide(remarques: RemarqueRelecture[]): string | null {
  return remarques.length === 0 ? "Rien à signaler" : null;
}

// Les phrases de `rejets` écrites par `agent/src/constat/relecture.py`. Une remarque écartée
// compte pour 1 ; « N remarques … » en compte N ; tout le reste (réductions du plafond d'entrée,
// phrase inconnue) est une note, jamais comptée.
const RE_UNE_REMARQUE = /^Remarque (sur .+ )?écartée :/;
const RE_PLUSIEURS_REMARQUES =
  /^(\d+) remarques? (mal formées? écartées?|au-delà de \d+ écartées)\.$/;

function remarquesEcarteesPar(rejet: string): number | null {
  if (RE_UNE_REMARQUE.test(rejet)) return 1;
  const plusieurs = RE_PLUSIEURS_REMARQUES.exec(rejet);
  return plusieurs ? Number(plusieurs[1]) : null;
}

/** Compte les remarques écartées par le contrôle ; `null` s'il n'y en a aucune. */
export function libelleRejets(rejets: string[]): string | null {
  const nombre = rejets.reduce((somme, r) => somme + (remarquesEcarteesPar(r) ?? 0), 0);
  if (nombre === 0) return null;
  return nombre === 1
    ? "1 remarque écartée par le contrôle"
    : `${nombre} remarques écartées par le contrôle`;
}

/** Notes du serveur (réductions du plafond d'entrée) : les rejets qui ne sont pas des remarques. */
export function notesDeRelecture(rejets: string[]): string[] {
  return rejets.filter((r) => remarquesEcarteesPar(r) === null);
}

export function cibleEditionRemarque(remarque: RemarqueRelecture): CibleEdition {
  return { chemin: remarque.chemin, diapositive: diapositiveDe(remarque.chemin) };
}

export function peutRelire(aRejeu: boolean): boolean {
  return aRejeu;
}

export function cleVersionRelecture(support: string, version: number): string {
  return `${support}\u0000${version}`;
}

const NATURES: Record<NatureRemarque, string> = {
  texte_contredit_donnees: "Texte contredit par les données",
  conclusion_non_etayee: "Conclusion non étayée",
  redite: "Redite",
  titre_sans_message: "Titre sans message",
  cause_non_etayee: "Cause non étayée",
  ordre: "Ordre",
  manque: "Manque",
};

export function libelleNatureRemarque(nature: NatureRemarque): string {
  return NATURES[nature] ?? nature;
}
