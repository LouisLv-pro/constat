// Spec 44 : questions de départ (état vide) et suites après une réponse. Logique pure : les
// propositions viennent du graphe `projet` (`suggerer`), les suites se calculent ici depuis
// l'état du dernier tour. Aucune proposition ne s'envoie seule.
import type { Suggestion } from "@/lib/projets";
import { estReserve, litUneAnalyse } from "./etapes";

export const MESSAGE_SANS_SOURCE = "Dépose une source pour commencer";
export const TEXTE_FAIRE_SUPPORT = "Fais-en un support.";
export const MAX_SUITES = 3;

export type EtatVide =
  | { mode: "sans_source"; message: string }
  | { mode: "propositions"; propositions: Suggestion[] }
  | { mode: "vide" };

/** Sans source on invite toujours à déposer, même si le réglage est coupé. */
export function etatVideConversation({
  aDesSources,
  propositions,
  actif,
}: {
  aDesSources: boolean;
  propositions: readonly Suggestion[];
  actif: boolean;
}): EtatVide {
  if (!aDesSources) return { mode: "sans_source", message: MESSAGE_SANS_SOURCE };
  if (!actif || propositions.length === 0) return { mode: "vide" };
  return { mode: "propositions", propositions: [...propositions] };
}

/** Un clic insère le texte dans la saisie, sans l'envoyer. */
export function clicProposition(
  proposition: Pick<Suggestion, "texte">,
  cibles: { definirSaisie: (texte: string) => void; envoyer?: () => void },
): void {
  cibles.definirSaisie(proposition.texte);
}

export type ActionSuite =
  | "faire_support"
  | "certifier"
  | "modifier_textes"
  | "voir_preuves"
  | "automatiser"
  | "voir_a_verifier"
  | "reessayer"
  | "voir_avertissement";

export type ActionPanneau = Exclude<ActionSuite, "faire_support">;

export interface Suite {
  action: ActionSuite;
  libelle: string;
  insertion?: string;
}

export interface EtatDernierTour {
  enCours: boolean;
  saisie: string;
  actif: boolean;
  aAnalyse: boolean;
  aSupport: boolean;
  supportAVerifier: boolean;
  refusSansSuite: boolean;
  requeteAvecAvertissement: boolean;
  /** Les analyses du tour sont déjà des requêtes certifiées du projet. */
  certifiee?: boolean;
}

/** Trois suites au plus, dans l'ordre du tableau de la spec ; aucune pendant un tour ou une frappe. */
export function suitesDuTour(etat: EtatDernierTour): Suite[] {
  if (!etat.actif || etat.enCours || etat.saisie.length > 0) return [];
  const suites: Suite[] = [];
  if (etat.aSupport) {
    suites.push(
      { action: "modifier_textes", libelle: "Modifier les textes" },
      { action: "voir_preuves", libelle: "Voir les preuves" },
      { action: "automatiser", libelle: "Automatiser" },
    );
    // Un support à vérifier prend la place de la dernière suite : trois au plus.
    if (etat.supportAVerifier) {
      suites.splice(MAX_SUITES - 1, 0, {
        action: "voir_a_verifier",
        libelle: "Voir ce qui est à vérifier",
      });
    }
  } else if (etat.aAnalyse) {
    suites.push({
      action: "faire_support",
      libelle: "En faire un support",
      insertion: TEXTE_FAIRE_SUPPORT,
    });
    if (!etat.certifiee) suites.push({ action: "certifier", libelle: "Certifier cette requête" });
  }
  if (etat.refusSansSuite) suites.push({ action: "reessayer", libelle: "Réessayer" });
  if (etat.requeteAvecAvertissement) {
    suites.push({ action: "voir_avertissement", libelle: "Voir l'avertissement" });
  }
  return suites.slice(0, MAX_SUITES);
}

/** « En faire un support » insère sans envoyer ; les autres ouvrent un panneau ou une boîte. */
export function clicSuite(
  suite: Suite,
  cibles: {
    definirSaisie: (texte: string) => void;
    envoyer?: () => void;
    ouvrir: (action: ActionPanneau) => void;
  },
): void {
  if (suite.action === "faire_support") {
    cibles.definirSaisie(suite.insertion ?? TEXTE_FAIRE_SUPPORT);
    return;
  }
  cibles.ouvrir(suite.action);
}

/** Une étape du dernier tour, telle que `etapeDeAppel` la lit. */
export interface EtapeDuTour {
  nom: string;
  etat: "en-cours" | "reussi" | "refuse";
  avertissements?: { classe: string }[];
}

/** État du dernier tour (sans `enCours`, `saisie` ni `actif`), déduit de ses étapes d'outils. */
export function etatDesEtapes(
  etapes: readonly EtapeDuTour[],
  supportAVerifier: boolean,
): Pick<
  EtatDernierTour,
  "aAnalyse" | "aSupport" | "supportAVerifier" | "refusSansSuite" | "requeteAvecAvertissement"
> {
  const reussies = etapes.filter((e) => e.etat === "reussi");
  const analyses = reussies.filter((e) => litUneAnalyse(e.nom));
  const supports = reussies.filter((e) => e.nom === "composer_support");
  const derniere = etapes[etapes.length - 1];
  return {
    aAnalyse: analyses.length > 0,
    aSupport: supports.length > 0,
    supportAVerifier: supports.length > 0 && supportAVerifier,
    // Un refus compte seulement s'il est la dernière étape : une réussite plus tard lui donne suite.
    refusSansSuite: derniere?.etat === "refuse",
    // Spec 74 : seulement une réserve (`demontre`) mérite « Voir l'avertissement ».
    requeteAvecAvertissement: (analyses[analyses.length - 1]?.avertissements ?? []).some(
      estReserve,
    ),
  };
}
