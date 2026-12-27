// Spec 62 : logique pure du formulaire de la rubrique Général (réglages du harnais modifiables).
// La saisie ne porte que les champs touchés, en texte brut ; la validation locale reprend les
// bornes que l'agent rend avec chaque réglage (le serveur revalide tout).

import { libelleReflexion } from "@/features/chat/reflexion";
import type { Reglage } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";

export type Saisie = Record<string, string>;
export type ValeursReglages = Record<string, string | number>;
export type DefinirReglages = (valeurs: ValeursReglages) => Promise<unknown>;

export interface OptionChamp {
  valeur: string;
  libelle: string;
}

export interface ChampReglage {
  nom: string;
  libelle: string;
  champ: "liste" | "nombre" | "texte";
  options: OptionChamp[];
  verrouille: boolean;
  mention: string | null;
  retablir: boolean;
  /** Spec 94 : ni « Défaut : », ni « Rétablir le défaut » (la valeur de repli n'est pas un choix). */
  sansDefaut: boolean;
  /** Spec 94 : jamais choisi, le champ dit « À choisir ». */
  aChoisir: boolean;
}

export interface Enregistrement {
  statut: string | null;
  erreurs: Record<string, string>;
  erreur: string | null;
}

/** Nom du réglage dont la liste porte les niveaux de réflexion (« Auto » est la valeur vide). */
const REFLEXION = "NIVEAU_RAISONNEMENT";
/** Spec 94 : le modèle par défaut se choisit ; sa valeur de repli n'est pas montrée. */
const MODELE = "MODEL";

function aChoisir(reglage: Reglage): boolean {
  return reglage.nom === MODELE && reglage.source === "defaut";
}

/**
 * Spec 94 : tant que rien n'est choisi, `MODEL` n'a pas de valeur dans le formulaire. La valeur de
 * repli du code ne s'y voit pas, et la choisir compte comme un changement à enregistrer.
 */
export function sansValeurDeRepli(reglages: Reglage[]): Reglage[] {
  return reglages.map((r) => (aChoisir(r) ? { ...r, valeur: "" } : r));
}

function formaterNombre(valeur: number): string {
  return valeur.toLocaleString("fr-FR", { maximumFractionDigits: 6 });
}

/** Nom du modèle et `id` pour les options de `MODEL`, quand le catalogue donne le nom. */
export type NomsModeles = Record<string, string>;

function libelleOption(reglage: Reglage, valeur: string, noms: NomsModeles): string {
  if (reglage.nom === REFLEXION) return libelleReflexion(valeur === "" ? null : valeur);
  const nom = noms[valeur];
  return nom && nom !== valeur ? `${nom} (${valeur})` : valeur;
}

export function champReglage(reglage: Reglage, noms: NomsModeles = {}): ChampReglage {
  const verrouille = reglage.source === "environnement";
  const liste = reglage.type === "liste";
  const choix = reglage.choix ?? [];
  const courante = String(reglage.valeur);
  const options = choix.map((valeur) => ({
    valeur,
    libelle: libelleOption(reglage, valeur, noms),
  }));
  // Valeur en usage hors des choix (`CONSTAT_MODEL` posé hors des modèles permis) : sans option, la
  // liste s'afficherait vide.
  if (liste && !choix.includes(courante) && !aChoisir(reglage)) {
    options.unshift({ valeur: courante, libelle: `${courante} (hors liste)` });
  }
  return {
    nom: reglage.nom,
    libelle: reglage.libelle,
    champ: liste ? "liste" : reglage.type === "texte" ? "texte" : "nombre",
    options: liste ? options : [],
    verrouille,
    mention: verrouille ? `fixé par l'environnement (CONSTAT_${reglage.nom})` : null,
    retablir: reglage.source === "utilisateur" && reglage.nom !== MODELE,
    sansDefaut: reglage.nom === MODELE,
    aChoisir: aChoisir(reglage),
  };
}

/** Texte d'une valeur dans son champ : virgule décimale, sans séparateur de milliers. */
export function texteValeur(valeur: string | number): string {
  return typeof valeur === "number" ? String(valeur).replace(".", ",") : valeur;
}

/** Valeur lisible pour l'aide sous le libellé (le défaut, par exemple). */
export function valeurAffichee(reglage: Reglage, valeur: string | number, noms: NomsModeles = {}) {
  if (reglage.type === "liste") return libelleOption(reglage, String(valeur), noms);
  return typeof valeur === "number" ? formaterNombre(valeur) : valeur;
}

function lireNombre(brut: string): number | null {
  // Espaces (normales, insécables, fines insécables) : séparateurs de milliers, comme à l'affichage.
  const propre = brut.replace(/\s/gu, "").replace(",", ".");
  if (!/^-?\d+(\.\d+)?$/.test(propre)) return null;
  return Number(propre);
}

function bornes(reglage: Reglage): string {
  const min = reglage.min === null ? "" : formaterNombre(reglage.min);
  const max = reglage.max === null ? "" : formaterNombre(reglage.max);
  return `entre ${min} et ${max}`;
}

/** Message de refus d'une saisie brute, ou `null` si elle est acceptée. */
function refus(reglage: Reglage, brut: string): string | null {
  if (reglage.type === "liste") {
    return (reglage.choix ?? []).includes(brut) ? null : "Choisis une des valeurs proposées.";
  }
  if (reglage.type === "texte") {
    const min = reglage.min ?? 1;
    const max = reglage.max ?? 100;
    const sens = `${formaterNombre(min)} à ${formaterNombre(max)} caractères, sans espace`;
    if (brut.length < min || brut.length > max || /\s/.test(brut)) return `Texte de ${sens}.`;
    return null;
  }
  const nombre = lireNombre(brut);
  const attendu = reglage.type === "entier" ? "Entier" : "Nombre";
  if (nombre === null || (reglage.type === "entier" && !Number.isInteger(nombre))) {
    return `${attendu} ${bornes(reglage)}.`;
  }
  const hors =
    (reglage.min !== null && nombre < reglage.min) ||
    (reglage.max !== null && nombre > reglage.max);
  return hors ? `${attendu} ${bornes(reglage)}.` : null;
}

function modifiables(reglages: Reglage[], saisie: Saisie): Reglage[] {
  return reglages.filter((r) => r.source !== "environnement" && r.nom in saisie);
}

/** `{NOM: message}` des champs refusés : seuls les champs touchés, jamais un champ verrouillé. */
export function erreursSaisie(reglages: Reglage[], saisie: Saisie): Record<string, string> {
  const erreurs: Record<string, string> = {};
  for (const r of modifiables(reglages, saisie)) {
    const message = refus(r, saisie[r.nom] ?? "");
    if (message) erreurs[r.nom] = message;
  }
  return erreurs;
}

/** Valeur typée d'une saisie acceptée, ou `null` quand elle égale la valeur en usage. */
function valeurChangee(reglage: Reglage, brut: string): string | number | null {
  if (reglage.type === "liste") return brut === String(reglage.valeur) ? null : brut;
  if (reglage.type === "texte") return brut === reglage.valeur ? null : brut;
  const nombre = lireNombre(brut);
  return nombre === null || nombre === reglage.valeur ? null : nombre;
}

function valeursChangees(reglages: Reglage[], saisie: Saisie): ValeursReglages {
  const valeurs: ValeursReglages = {};
  for (const r of modifiables(reglages, saisie)) {
    const valeur = valeurChangee(r, saisie[r.nom] ?? "");
    if (valeur !== null) valeurs[r.nom] = valeur;
  }
  return valeurs;
}

export function peutEnregistrer(reglages: Reglage[], saisie: Saisie): boolean {
  if (Object.keys(erreursSaisie(reglages, saisie)).length > 0) return false;
  return Object.keys(valeursChangees(reglages, saisie)).length > 0;
}

/** Vrai quand une valeur saisie diffère de la valeur en usage (drapeau de la garde, spec 48). */
export function saisieModifiee(reglages: Reglage[], saisie: Saisie): boolean {
  const nonNumeriques = modifiables(reglages, saisie).some((r) => {
    const brut = saisie[r.nom] ?? "";
    // Un nombre illisible compte aussi comme saisie à garder : il n'est pas enregistré.
    return r.type !== "liste" && r.type !== "texte" && lireNombre(brut) === null;
  });
  return nonNumeriques || Object.keys(valeursChangees(reglages, saisie)).length > 0;
}

export async function enregistrerReglages(
  reglages: Reglage[],
  saisie: Saisie,
  definir: DefinirReglages,
): Promise<Enregistrement> {
  const erreurs = erreursSaisie(reglages, saisie);
  if (Object.keys(erreurs).length > 0) return { statut: null, erreurs, erreur: null };
  const valeurs = valeursChangees(reglages, saisie);
  if (Object.keys(valeurs).length === 0) return { statut: null, erreurs: {}, erreur: null };
  try {
    await definir(valeurs);
  } catch (e) {
    return { statut: null, erreurs: {}, erreur: messageErreur(e) };
  }
  return { statut: "Enregistré", erreurs: {}, erreur: null };
}

export interface RefusServeur {
  /** Refus rattachés à un champ, par nom de réglage. */
  parChamp: Record<string, string>;
  /** Segments sans nom reconnu, à afficher en tête du formulaire. */
  general: string | null;
}

/**
 * Découpe le refus du serveur (« Libellé (NOM) : raison. » joints par « ; ») pour l'afficher sous
 * chaque champ concerné.
 */
export function refusParChamp(message: string, reglages: Reglage[]): RefusServeur {
  const noms = new Set(reglages.map((r) => r.nom));
  const parChamp: Record<string, string> = {};
  const autres: string[] = [];
  for (const segment of message.split(" ; ")) {
    const nom = /\(([A-Z0-9_]+)\)/.exec(segment)?.[1];
    if (nom && noms.has(nom)) parChamp[nom] = segment.trim();
    else if (segment.trim()) autres.push(segment.trim());
  }
  return { parChamp, general: autres.length > 0 ? autres.join(" ; ") : null };
}
