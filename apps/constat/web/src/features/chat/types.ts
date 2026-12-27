import type { BaseMessage } from "@langchain/core/messages";
import type { Composition } from "@/features/visionneuse/types";
import type { ChiffresDuTour } from "./chiffres";
import type { UsageFil } from "./coutFil";
import type { DetailDuTour } from "./detailTour";
import type { Enregistrement } from "./enregistrements";
import type { AvertissementClasse } from "./etapes";

/** Fiche d'un support produit dans le fil (clé `artefacts` de l'état Python). */
export interface Artefact {
  support: string;
  version: number;
  titre: string;
  diapositives: number;
  /** Spec 93 : pour un compte rendu seulement. */
  mise_en_page?: { forme: "compte_rendu"; pages: number | null };
  pages?: number;
  avertissements: string[];
  /** Niveau de confiance des chiffres (spec 29, spec 51) ; sans `citations` ni `provenance`. */
  confiance?: "verifie" | "verifie_avec_citations" | "a_verifier" | "non_verifie";
}

/** Spec 109 : référence d'un affichage, sans aucune valeur ; ses données se lisent à part. */
export interface AffichageDuFil {
  affichage: string;
  analyse: string;
  forme: Composition;
  /** Nombre de lignes à dessiner (tableau, barres, carte de chaleur) : la place se réserve avant la lecture. */
  lignes: number;
}

/** Spec 112 : référence d'un tableau de bord composé ou modifié dans le fil, sans aucune valeur. */
export interface TableauDuFil {
  tableau: string;
  version: number;
  titre: string;
}

/** Une décision de la batterie Jev du tour (spec 42). */
export interface DecisionDuTour {
  mode: "ombre" | "actif";
  reponse: string | boolean;
  probabilite: number;
}

// Reflet de l'état de l'agent (Python, spec 02). À compléter quand l'état gagne une clé.
export interface AgentState {
  messages: BaseMessage[];
  /** Identifiant du projet, envoyé avec chaque message. */
  projet: string;
  artefacts: Artefact[];
  /** Cumul des tokens consommés par le modèle dans ce fil. */
  tokens: number;
  /** Plafond de tokens par fil, posé par l'agent à chaque tour (absent d'un fil plus ancien). */
  budget?: number;
  /** Ids des documents chargés pour le tour (spec 17), remplacés à chaque tour. */
  documents?: string[];
  /** Skill appelé par `/nom` pour le tour (spec 18) ; null sans appel. */
  skill?: string | null;
  /** Agent de l'utilisateur du fil (spec 20) ; absent ou null : l'analyste par défaut. */
  agent_utilisateur?: string | null;
  /** Cumul des tokens lus en cache dans ce fil (spec 23) ; absent d'un fil plus ancien. */
  tokens_cache?: number;
  /** Bloc `<contexte_tour>` du tour (spec 23), remplacé à chaque tour ; non affiché. */
  contexte_tour?: string;
  /** Erreur classée du dernier appel au modèle (spec 09), remise à null au début du tour. */
  erreur?: {
    classe: string;
    message: string;
    reessayable: boolean;
    remise_a: string | null;
  } | null;
  /** Modèle choisi pour ce fil (spec 33) ; absent ou null : celui du projet ou le défaut. */
  modele?: string | null;
  /** Niveau de réflexion du fil (spec 61), envoyé avec chaque message ; absent ou null : Auto. */
  raisonnement?: string | null;
  /** Cumul d'usage et de coût du fil (spec 33, `tokens_sans_prix` spec 54) ; absent d'un fil plus ancien. */
  usage?: UsageFil;
  /** Ids des analyses calculées ou citées dans ce fil (spec 40), cumulés sans doublon. */
  analyses_du_fil?: string[];
  /** Avertissements classés d'`interroger` par id d'appel (spec 74), comme `artifact` du message. */
  avertissements_outils?: Record<string, AvertissementClasse[]>;
  /** Contrôle des chiffres du dernier message de l'IA (spec 40) ; null sans contrôle. */
  chiffres_du_tour?: ChiffresDuTour | null;
  /** Ce que l'agent enregistre dans le projet, par id d'appel (spec 92). */
  enregistrements?: Record<string, Enregistrement>;
  /** Graphiques et tableaux montrés dans la conversation, par id d'appel d'`afficher` (spec 109). */
  affichages?: Record<string, AffichageDuFil>;
  /** Tableaux de bord composés ou modifiés, par id d'appel (spec 112). */
  tableaux_de_bord?: Record<string, TableauDuFil>;
  /** Le tableau affiché à droite, envoyé avec chaque message ; `null` : aucun (spec 112). */
  tableau_ouvert?: string | null;
  /**
   * Réponses de la batterie Jev du tour (spec 42 : nature, skill ; spec 92 : a_enregistrer,
   * destination ; spec 112 : trame), remplacées à chaque tour.
   */
  decisions_du_tour?: Record<string, DecisionDuTour>;
  /** Relevé local du dernier tour (spec 41 : gardes, tête, queue, modèle, appels, contexte fixe). */
  detail_du_tour?: DetailDuTour | null;
  /** Taille du contexte du dernier appel, ou estimation si l'appel a été bloqué (spec 54). */
  taille_contexte?: number;
  /** `tool_call_id` des résultats d'`interroger` élagués de l'envoi au modèle (spec 54). */
  elagues?: string[];
}
