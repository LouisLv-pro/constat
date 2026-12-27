// Spec 20 : relecture par champ d'une proposition de l'assistant `documenter`. Fonctions pures.
import type { ColonneContrat, Contrat } from "@/lib/projets";

/** Ce que la relecture lit du contrat : forme large, comme `champsModifies` de `./donnees`. */
type ContratRelu = Pick<Contrat, "titre" | "description" | "grain"> & {
  colonnes: Pick<ColonneContrat, "nom" | "libelle" | "description" | "unite">[];
};

export interface ColonneProposee {
  nom: string;
  libelle?: string;
  description?: string;
  unite?: string;
}

/** Proposition de `documenter` : tout est facultatif, seul ce qui est proposé se relit. */
export interface PropositionDocumentation {
  titre?: string;
  description?: string;
  grain?: string;
  colonnes?: ColonneProposee[];
}

export interface ChampARelire {
  /** `titre`, `description`, `grain` ou `colonnes.<nom>.<champ>`. */
  chemin: string;
  actuel: string;
  propose: string;
  coche: boolean;
}

const CHAMPS_ENTETE = ["titre", "description", "grain"] as const;
const CHAMPS_COLONNE = ["libelle", "description", "unite"] as const;

/**
 * Colonne et champ d'un chemin `colonnes.<nom>.<champ>`, ou `null` pour un champ d'en-tête.
 * Le champ ne contient jamais de point, le nom de colonne si (`prix.ht`) : on coupe au dernier.
 */
export function decouperChemin(chemin: string): { nom: string; champ: string } | null {
  const prefixe = "colonnes.";
  if (!chemin.startsWith(prefixe)) return null;
  const reste = chemin.slice(prefixe.length);
  const point = reste.lastIndexOf(".");
  return { nom: reste.slice(0, point), champ: reste.slice(point + 1) };
}

/** Un champ par valeur proposée ; coché seulement si la valeur actuelle est vide. */
export function champsARelire(
  contrat: ContratRelu,
  proposition: PropositionDocumentation,
): ChampARelire[] {
  const champs: ChampARelire[] = [];
  for (const cle of CHAMPS_ENTETE) {
    const propose = proposition[cle];
    if (propose === undefined) continue;
    // Un `null` du contrat compte comme vide.
    const actuel = (contrat[cle] as string | null) ?? "";
    champs.push({ chemin: cle, actuel, propose, coche: actuel === "" });
  }
  for (const colonne of proposition.colonnes ?? []) {
    const existante = contrat.colonnes.find((c) => c.nom === colonne.nom);
    for (const cle of CHAMPS_COLONNE) {
      const propose = colonne[cle];
      if (propose === undefined) continue;
      const actuel = existante?.[cle] ?? "";
      champs.push({
        chemin: `colonnes.${colonne.nom}.${cle}`,
        actuel,
        propose,
        coche: actuel === "",
      });
    }
  }
  return champs;
}

/** Cases changées à la main, par chemin, avec la valeur actuelle affichée à ce moment. */
export type ChoixRelecture = Record<string, { actuel: unknown; coche: boolean }>;

/**
 * Les champs, recalculés sur le contrat enregistré, avec les cases de l'utilisateur. Une case cochée
 * ne vaut que pour la valeur qu'il voyait : changée depuis, le champ reprend sa case par défaut. Une
 * case décochée le reste.
 */
export function avecChoix<T extends { chemin: string; actuel: unknown; coche: boolean }>(
  champs: T[],
  choix: ChoixRelecture,
): T[] {
  return champs.map((champ) => {
    const fait = choix[champ.chemin];
    if (!fait) return champ;
    const inchange = JSON.stringify(fait.actuel) === JSON.stringify(champ.actuel);
    return inchange || !fait.coche ? { ...champ, coche: fait.coche } : champ;
  });
}

/** Contrat à envoyer à `definir_contrat` : seuls les champs cochés prennent la proposition. */
export function appliquerSelection<C extends ContratRelu>(contrat: C, champs: ChampARelire[]): C {
  const resultat = structuredClone(contrat);
  for (const champ of champs) {
    if (!champ.coche) continue;
    const colonne = decouperChemin(champ.chemin);
    if (!colonne) {
      resultat[champ.chemin as (typeof CHAMPS_ENTETE)[number]] = champ.propose;
    } else {
      const cible = resultat.colonnes.find((c) => c.nom === colonne.nom);
      if (cible) cible[colonne.champ as (typeof CHAMPS_COLONNE)[number]] = champ.propose;
    }
  }
  return resultat;
}
