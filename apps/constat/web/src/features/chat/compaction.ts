// Spec 54, interface : étape élaguée, bandeau de relais, création du fil neuf, liens entre fils
// et texte du budget. Fonctions pures : le serveur décide (élagage, relais, budget), le front
// ne fait que le dire.
import { formatDollars } from "@/lib/format";
import { titreDepuis } from "@/lib/conversations";
import type { UsageFil } from "./coutFil";

const formatNombre = new Intl.NumberFormat("fr-FR");

/** Seuil de la taille du contexte au-delà duquel le relais est proposé (`SEUIL_RELAIS_TOKENS`). */
export const SEUIL_RELAIS_TOKENS = 60_000;

/** Part du budget consommée à partir de laquelle le relais est proposé. */
const PART_BUDGET_PROCHE = 0.9;

export const PHRASE_BANDEAU_RELAIS =
  "Cette conversation devient longue. Poursuivre dans une nouvelle conversation";

/** Message d'arrêt du serveur (`BUDGET_ATTEINT`), repris tel quel par l'interface. */
export const TEXTE_BUDGET_ATTEINT =
  "Le budget de cette conversation est atteint. Poursuis dans une nouvelle conversation : elle reprendra ses analyses, ses supports et tes dernières demandes.";

export const MENTION_ELAGUEE = "non renvoyée au modèle";

/**
 * Une étape élaguée garde son résultat à l'écran : seule la copie envoyée au modèle est réduite.
 * L'interface le dit par une mention ; un fil ancien sans `elagues` n'en porte aucune.
 */
export function presentationEtapeElaguee(
  etape: { id: string },
  elagues: readonly string[] | undefined,
): { mention: string | null } {
  return { mention: elagues?.includes(etape.id) ? MENTION_ELAGUEE : null };
}

export type MotifRelais = "contexte" | "budget_proche" | "budget_atteint";

export interface EtatBandeau {
  tailleContexte?: number;
  seuilRelais?: number;
  tokens?: number;
  budgetTokens?: number;
  cout?: number | null;
  origineCout?: UsageFil["origine"];
  budgetCout?: number | null;
  /** Tokens des appels sans prix (`usage.tokens_sans_prix`, spec 54). */
  tokensSansPrix?: number;
}

export interface BandeauRelais {
  texte: string;
  motif: MotifRelais;
}

/** Le coût du fil est connu (prix du modèle) : c'est alors lui qui compte, pas les tokens. */
export function coutConnu(
  usage: { cout?: number | null; origine?: UsageFil["origine"] } | undefined,
): usage is { cout: number; origine: "rapporte" | "estime" } {
  return (
    usage !== undefined &&
    usage.origine !== undefined &&
    usage.origine !== "inconnu" &&
    typeof usage.cout === "number"
  );
}

type EtatBudget = "libre" | "proche" | "atteint";

function etatBudget(etat: EtatBandeau): EtatBudget {
  const { origineCout, budgetCout } = etat;
  const usage = { cout: etat.cout, origine: origineCout };
  if (coutConnu(usage)) {
    const { cout } = usage;
    // Un prix connu sans budget en coût connu : le serveur compte alors les tokens.
    if (typeof budgetCout === "number" && budgetCout > 0) {
      // Fil mêlé : les tokens des appels sans prix arrêtent aussi le fil (règle du serveur).
      const { tokensSansPrix = 0, budgetTokens } = etat;
      const avecTokens = typeof budgetTokens === "number" && budgetTokens > 0;
      if (cout >= budgetCout || (avecTokens && tokensSansPrix >= budgetTokens)) return "atteint";
      // La tolérance évite qu'un 1,8 sur 2 flotte à 89,99999 %.
      const procheCout = cout >= budgetCout * PART_BUDGET_PROCHE - 1e-9;
      const procheTokens = avecTokens && tokensSansPrix * 10 >= budgetTokens * 9;
      return procheCout || procheTokens ? "proche" : "libre";
    }
    if (budgetCout === undefined) return "libre";
  }
  const { tokens = 0, budgetTokens } = etat;
  if (!budgetTokens || budgetTokens <= 0) return "libre";
  if (tokens >= budgetTokens) return "atteint";
  return tokens * 10 >= budgetTokens * 9 ? "proche" : "libre";
}

/**
 * Bandeau de relais (spec 54) : contexte trop long, budget consommé à 90 % ou atteint. `null`
 * quand tout est sous les seuils ou inconnu. Le bandeau ne bloque rien.
 */
export function bandeauRelais(etat: EtatBandeau): BandeauRelais | null {
  const budget = etatBudget(etat);
  let motif: MotifRelais | null = null;
  if (budget === "atteint") motif = "budget_atteint";
  else if (budget === "proche") motif = "budget_proche";
  else if ((etat.tailleContexte ?? 0) > (etat.seuilRelais ?? SEUIL_RELAIS_TOKENS)) {
    motif = "contexte";
  }
  return motif ? { texte: PHRASE_BANDEAU_RELAIS, motif } : null;
}

export interface MetadonneesRelais {
  projet: string;
  titre: string;
  relais: string;
  suite_de: string;
}

const RE_PREFIXE_SUITE = /^(?:suite de(?:\s+|$))+/i;

/**
 * Titre du fil neuf : « Suite de <titre> », sur une ligne. Un préfixe « Suite de » déjà présent
 * est retiré (les suites ne s'empilent pas) et le titre est coupé à `LONGUEUR_TITRE`.
 */
export function titreDeSuite(titreFil: string): string {
  const titre = titreFil.replace(/\s+/g, " ").trim().replace(RE_PREFIXE_SUITE, "");
  return titre ? titreDepuis(`Suite de ${titre}`) : "Suite d'une conversation";
}

/** Seuil du relais lu dans le catalogue du serveur ; le défaut quand il manque ou est invalide. */
export function seuilDuRelais(valeur: unknown): number {
  return typeof valeur === "number" && Number.isFinite(valeur) && valeur > 0
    ? valeur
    : SEUIL_RELAIS_TOKENS;
}

/** « Poursuivre » reste inactif pendant un tour (le relais serait bâti sur un état partiel). */
export function poursuivreDesactive({
  tourEnCours,
  relaisEnCours,
}: {
  tourEnCours: boolean;
  relaisEnCours: boolean;
}): boolean {
  return tourEnCours || relaisEnCours;
}

/** Texte du bandeau : court quand le budget est atteint (le serveur a déjà écrit son message). */
export function constatBandeau(motif: MotifRelais): string {
  return motif === "budget_atteint" ? "Budget atteint." : "Cette conversation devient longue.";
}

/** Phrase annoncée une fois, par la région vivante, quand le bandeau apparaît ou change de motif. */
export function annonceBandeau(motif: MotifRelais): string {
  return motif === "budget_atteint"
    ? "Budget de la conversation atteint. Tu peux la poursuivre dans une nouvelle conversation."
    : "Cette conversation devient longue. Tu peux la poursuivre dans une nouvelle conversation.";
}

/**
 * Fils à lire un par un parce que la liste (première page) ne les contient pas : le fil courant
 * et le fil dont il est la suite. Ceux déjà lus (même vides) ne sont pas redemandés.
 */
export function idsDeFilsAChercher(
  filId: string | null,
  fils: readonly { id: string; suiteDe?: string | null }[],
  lus: Readonly<Record<string, { suiteDe?: string | null } | null>>,
): string[] {
  if (!filId) return [];
  const connu = (id: string) => fils.find((f) => f.id === id) ?? lus[id];
  const courant = connu(filId);
  if (courant === undefined) return [filId];
  const parent = courant?.suiteDe;
  return parent && connu(parent) === undefined ? [parent] : [];
}

/** La suite la plus récente d'un fil déjà poursuivi, ou `null` : le bandeau l'ouvre au lieu d'en créer une. */
export function suiteExistante(
  filCourant: { id: string; suite_de?: string | null },
  fils: readonly FilResume[],
): LienFil | null {
  return liensDeRelais(filCourant, fils).suivants[0] ?? null;
}

/**
 * « Poursuivre » : crée le fil neuf avec le relais et l'id du fil quitté en métadonnées. La saisie
 * du fil neuf est vide : le relais n'est ni un brouillon ni un message (il est lu par le serveur
 * à chaque tour, dans la queue).
 */
export async function poursuivreAvecRelais({
  projet,
  filQuitte,
  titreFil,
  relais,
  creerFil,
}: {
  projet: string;
  filQuitte: string;
  titreFil: string;
  relais: string;
  creerFil: (metadata: MetadonneesRelais) => Promise<string>;
}): Promise<{ fil: string; saisie: string }> {
  const fil = await creerFil({
    projet,
    titre: titreDeSuite(titreFil),
    relais,
    suite_de: filQuitte,
  });
  return { fil, saisie: "" };
}

export interface FilResume {
  id: string;
  titre: string;
  suite_de?: string | null;
}

export interface LienFil {
  id: string;
  libelle: string;
}

/**
 * « Suite de <titre> » sur le fil neuf, « Poursuivie dans <titre> » sur le fil quitté. Un titre
 * qui commence déjà par « Suite de » n'est pas préfixé une seconde fois.
 */
export function liensDeRelais(
  filCourant: { id: string; suite_de?: string | null },
  fils: readonly FilResume[],
): { precedent: LienFil | null; suivants: LienFil[] } {
  const parent = filCourant.suite_de ? fils.find((f) => f.id === filCourant.suite_de) : undefined;
  return {
    precedent: parent
      ? {
          id: parent.id,
          libelle: /^suite de(\s|$)/i.test(parent.titre.trim())
            ? parent.titre.trim()
            : `Suite de ${parent.titre}`,
        }
      : null,
    suivants: fils
      .filter((f) => f.suite_de === filCourant.id)
      .map((f) => ({ id: f.id, libelle: `Poursuivie dans ${f.titre}` })),
  };
}

function montant(valeur: number): string {
  // « 2 $ » et non « 2,00 $ » pour un budget rond ; « 0,42 $ » pour un coût.
  return Number.isInteger(valeur) ? formatNombre.format(valeur) : formatDollars.format(valeur);
}

/**
 * Budget du fil dans son unité : « 0,42 $ sur 2 $ » quand un prix est connu, « N sur M tokens »
 * sinon, puis la taille du contexte du dernier appel quand elle est positive.
 */
export function texteBudgetFil({
  usage,
  budgetCout,
  tokens,
  budgetTokens,
  tailleContexte,
  tokensCache,
}: {
  usage?: UsageFil;
  budgetCout?: number | null;
  tokens: number;
  budgetTokens?: number;
  tailleContexte?: number;
  /** Tokens lus en cache dans le fil (spec 23) ; dit seulement quand il est positif. */
  tokensCache?: number;
}): string {
  let base: string;
  if (coutConnu(usage)) {
    base =
      typeof budgetCout === "number" && budgetCout > 0
        ? `${montant(usage.cout)} $ sur ${montant(budgetCout)} $`
        : `${montant(usage.cout)} $`;
    // Fil mêlé : la part sans prix n'est pas dans le coût, on la dit à côté.
    if (usage.tokens_sans_prix && usage.tokens_sans_prix > 0) {
      base += `, et ${formatNombre.format(usage.tokens_sans_prix)} tokens sans prix`;
    }
  } else {
    base = budgetTokens
      ? `${formatNombre.format(tokens)} sur ${formatNombre.format(budgetTokens)} tokens`
      : `${formatNombre.format(tokens)} tokens`;
  }
  const parties = [base];
  if (tailleContexte && tailleContexte > 0) {
    parties.push(`contexte du dernier appel : ${formatNombre.format(tailleContexte)} tokens`);
  }
  if (tokensCache && tokensCache > 0) {
    parties.push(`dont ${formatNombre.format(tokensCache)} lus en cache`);
  }
  return parties.join(", ");
}
