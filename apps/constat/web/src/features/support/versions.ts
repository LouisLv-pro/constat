// Spec 47 : versions lisibles d'un support. Logique pure pour le libellé du sélecteur, les
// entrées du menu des versions et les avertissements lus sur la version regardée.
import { libelleNonVerifies } from "@/features/parametres/automatisations";
import {
  libelleConfiance,
  nombreReserves,
  sensDemontre,
  type ConfianceSupport,
  type ConstatSens,
  type Eclairage,
  type Reserve,
} from "./preuves";

export type OrigineVersion = "composition" | "rejeu" | "edition" | "restauration";

export interface FicheVersion {
  support: string;
  version: number;
  titre: string;
  diapositives: number;
  avertissements: string[];
  origine?: OrigineVersion;
  publie_le?: string;
  confiance?: ConfianceSupport;
  textes_non_verifies?: { chemin: string; nombres: (string | number)[] }[];
  provenance?: {
    analyses: {
      id: string;
      avertissements: { code: string; texte: string; classe?: ConstatSens["classe"] }[];
    }[];
  };
  /** Constats de sens de la version (spec 31) ; absents s'il n'y en a aucun. */
  sens?: ConstatSens[];
  /** Spec 74 : réserves et éclairages lus avec la fiche. */
  reserves?: Reserve[];
  eclairages?: Eclairage[];
}

export interface EntreeMenuVersion {
  version: number;
  libelle: string;
  origine: string;
  date: string;
  confiance: string;
  /** Spec 74 : le compte des réserves (constats de sens démontrés compris), nom d'avant gardé. */
  nbAvertissements: number;
}

export interface AlertesVersion {
  reserves: Reserve[];
  /** Constats de sens démontrés (spec 74) ; les hypothèses ne s'affichent pas. */
  sens: ConstatSens[];
  eclairages: Eclairage[];
  nonVerifies: string | null;
}

const ORIGINES: Record<OrigineVersion, string> = {
  composition: "composition",
  rejeu: "rejeu",
  edition: "édition",
  restauration: "restauration",
};

const MOIS_COURTS = [
  "janv.",
  "févr.",
  "mars",
  "avr.",
  "mai",
  "juin",
  "juil.",
  "août",
  "sept.",
  "oct.",
  "nov.",
  "déc.",
] as const;

/** Libellé français de l'origine d'une version, ou chaîne vide si absente. */
export function libelleOrigineVersion(origine?: OrigineVersion | null): string {
  if (!origine) return "";
  return ORIGINES[origine] ?? "";
}

/** Date courte lisible (« 14 nov. ») depuis une date ISO, ou chaîne vide si absente/illisible. */
export function formaterDateCourte(publieLe?: string | null): string {
  if (!publieLe || !publieLe.trim()) return "";
  const date = new Date(publieLe);
  if (Number.isNaN(date.getTime())) return "";
  // Heure locale : « 14 nov. » est le jour où l'utilisateur a publié, pas celui du méridien de Greenwich.
  const mois = MOIS_COURTS[date.getMonth()];
  if (!mois) return "";
  return `${date.getDate()} ${mois}`;
}

/** Libellé du sélecteur : « v3 · édition · 14 nov. », sans séparateur orphelin. */
export function libelleVersion(
  fiche: Pick<FicheVersion, "version" | "origine" | "publie_le">,
): string {
  const morceaux = [
    `v${fiche.version}`,
    libelleOrigineVersion(fiche.origine),
    formaterDateCourte(fiche.publie_le),
  ].filter(Boolean);
  return morceaux.join(" · ");
}

/**
 * Vrai quand la fiche n'a pas encore ses réserves (spec 74) : celle du fil, publiée ou rendue par
 * une action, est légère (`reserves` et `eclairages` se calculent à la lecture des preuves).
 */
export function reservesAChercher(fiche: { reserves?: unknown }): boolean {
  return fiche.reserves === undefined;
}

/** Entrée détaillée du menu des versions : libellé, origine, date, confiance, réserves. */
export function entreeMenuVersion(fiche: FicheVersion): EntreeMenuVersion {
  const origine = libelleOrigineVersion(fiche.origine);
  const date = formaterDateCourte(fiche.publie_le);
  return {
    version: fiche.version,
    libelle: libelleVersion(fiche),
    origine,
    date,
    confiance: libelleConfiance(fiche),
    nbAvertissements: nombreReserves(fiche),
  };
}

/**
 * Les avertissements d'une version sont connus quand sa fiche vient d'une lecture des preuves
 * (confiance ou provenance présentes) ou qu'elle est la dernière version, dont la fiche est celle
 * du serveur. Sinon `entreeMenuVersion` rendrait « 0 » pour « inconnu ».
 */
export function avertissementsConnus(fiche: FicheVersion, estDerniere = false): boolean {
  return estDerniere || fiche.confiance !== undefined || fiche.provenance !== undefined;
}

/**
 * Réserves, éclairages et textes non vérifiés de la version regardée (jamais ceux de la dernière).
 * Spec 74 : `fiche.avertissements` (consignes au modèle) et les hypothèses n'y entrent pas.
 */
export function alertesVersion(
  fiches: readonly FicheVersion[],
  versionRegardee: number,
): AlertesVersion {
  const cible = fiches.find((f) => f.version === versionRegardee);
  if (!cible) return { reserves: [], sens: [], eclairages: [], nonVerifies: null };
  return {
    // Une réserve d'annexe s'affiche (avec « annexe ») sans entrer dans les comptes.
    reserves: cible.reserves ?? [],
    sens: (cible.sens ?? []).filter(sensDemontre),
    eclairages: cible.eclairages ?? [],
    nonVerifies: libelleNonVerifies(cible.textes_non_verifies),
  };
}
