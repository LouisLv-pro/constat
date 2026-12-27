// Rubrique Clés (spec 59) : lignes et enregistrement, sans DOM.
import { CLES_MODELE, type EtatCle } from "@/lib/cles";
import type { CleHarnais, ResultatTestCle } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { statutDEchec, statutDuResultat, type StatutTest } from "./testCle";

const FOURNISSEURS: Record<string, string> = {
  OPENROUTER_API_KEY: "OpenRouter",
  ANTHROPIC_API_KEY: "Anthropic",
  DEEPSEEK_API_KEY: "DeepSeek",
  TYPESAFE_API_KEY: "TypeSafe",
  LANGSMITH_API_KEY: "LangSmith",
};

export const AVIS_DEMARRAGE = "prise en compte au prochain démarrage du serveur";

export interface LigneCle {
  fournisseur: string;
  role: string;
  etat: string;
  source: string;
  fin: string;
  actions: string[];
}

/** Spec 108 : seule clé de service dont la région se choisit et que l'app sait vérifier. */
export const CLE_LANGSMITH = "LANGSMITH_API_KEY";

/** Clés de la rubrique Services (spec 72) : les clés de modèle vivent dans Fournisseurs. */
export const CLES_SERVICES = ["TYPESAFE_API_KEY", CLE_LANGSMITH];

/** Les clés de la rubrique Services, dans l'ordre reçu. */
export function clesServices<C extends { nom: string }>(cles: readonly C[]): C[] {
  return cles.filter((c) => CLES_SERVICES.includes(c.nom));
}

export function estCleModele(nom: string): boolean {
  return CLES_MODELE.includes(nom);
}

/** Ce que la ligne d'une clé affiche, et les actions qu'elle propose. */
export function ligneCle(cle: CleHarnais): LigneCle {
  const actions = [cle.presente ? "Remplacer" : "Ajouter"];
  if (cle.presente && estCleModele(cle.nom)) actions.push("Tester");
  if (cle.source === "trousseau") actions.push("Retirer");
  return {
    fournisseur: FOURNISSEURS[cle.nom] ?? cle.nom,
    role: cle.role,
    etat: cle.presente ? "présente" : "absente",
    source: cle.source ?? "",
    fin: cle.fin ? `…${cle.fin}` : "",
    actions,
  };
}

export interface ResultatSaisie {
  /** Contenu du champ après coup : toujours vide. */
  champ: string;
  cle: EtatCle | null;
  test: StatutTest | null;
  erreur: string | null;
  avis: string | null;
}

interface Dependances {
  enregistrer: (nom: string, valeur: string) => Promise<EtatCle>;
  tester: (nom: string) => Promise<ResultatTestCle>;
}

/**
 * Enregistre la clé, puis teste une clé de modèle. Une clé refusée par le fournisseur reste
 * enregistrée : ce n'est pas une erreur d'enregistrement.
 */
export async function enregistrerSaisie(
  cle: Pick<CleHarnais, "nom">,
  valeur: string,
  { enregistrer, tester }: Dependances,
): Promise<ResultatSaisie> {
  let etat: EtatCle;
  try {
    etat = await enregistrer(cle.nom, valeur);
  } catch (e) {
    return { champ: "", cle: null, test: null, erreur: messageErreur(e), avis: null };
  }
  if (!estCleModele(cle.nom)) {
    return { champ: "", cle: etat, test: null, erreur: null, avis: AVIS_DEMARRAGE };
  }
  let test: StatutTest;
  try {
    test = statutDuResultat(await tester(cle.nom));
  } catch (e) {
    test = statutDEchec(e);
  }
  return { champ: "", cle: etat, test, erreur: null, avis: null };
}
