// Spec 09, « Erreurs classées » : ce que l'interface affiche pour l'état `erreur` du fil, posé par
// l'agent (`{ classe, message, reessayable, remise_a }`).

import { LIENS_DIRECTS } from "@/features/parametres/rubriques";

export const CLASSES_ERREUR = [
  "cle_absente",
  "cle_refusee",
  "quota",
  "fournisseur",
  "reseau",
  "validation",
  "sortie_coupee",
  "inconnue",
] as const;

export type ClasseErreur = (typeof CLASSES_ERREUR)[number];

export interface ErreurEtat {
  classe: ClasseErreur;
  message: string;
  reessayable: boolean;
  remise_a: string | null;
}

export interface AffichageErreur {
  phrase: string;
  detail: string;
  reessayer: boolean;
  lienCles: boolean;
  /** Spec 81 : rubrique que le lien du message ouvre (`null` si aucune). */
  lienParametres: string | null;
}

// Une phrase fixe par classe : ce qui s'est passé, puis quoi faire. « Réessayer » suit le tableau
// de la spec, pas le champ `reessayable` de l'état.
const CLASSES: Record<ClasseErreur, { phrase: string; reessayer: boolean }> = {
  cle_absente: {
    phrase: "Clé de modèle absente : voir Paramètres, Fournisseurs.",
    reessayer: false,
  },
  cle_refusee: {
    phrase: "Le fournisseur refuse ta clé de modèle : remplace-la dans Paramètres, Fournisseurs.",
    reessayer: false,
  },
  quota: {
    phrase: "Quota atteint chez le fournisseur : attends un peu, puis réessaie.",
    reessayer: true,
  },
  fournisseur: {
    phrase: "Le fournisseur du modèle est en panne : réessaie dans un instant.",
    reessayer: true,
  },
  reseau: {
    phrase: "La connexion a échoué : contrôle ton réseau et que l'agent tourne, puis réessaie.",
    reessayer: true,
  },
  validation: {
    phrase:
      "Le fournisseur a refusé la demande : raccourcis-la ou ouvre une nouvelle conversation.",
    reessayer: false,
  },
  sortie_coupee: {
    phrase:
      "La réponse a été coupée par la limite de sortie. Relève « Tokens de sortie par appel » " +
      "dans Paramètres, Général, ou demande-la en plusieurs fois.",
    reessayer: false,
  },
  inconnue: { phrase: "Une erreur inattendue est survenue : réessaie.", reessayer: true },
};

export function affichageErreur(erreur: ErreurEtat): AffichageErreur {
  const { phrase, reessayer } = CLASSES[erreur.classe];
  return {
    phrase,
    detail: erreur.message,
    reessayer,
    lienCles: erreur.classe === "cle_absente",
    lienParametres: erreur.classe === "sortie_coupee" ? LIENS_DIRECTS.sortieCoupee : null,
  };
}

function estClasse(valeur: unknown): valeur is ClasseErreur {
  return typeof valeur === "string" && (CLASSES_ERREUR as readonly string[]).includes(valeur);
}

/** Lit `valeurs.erreur` d'un état de fil ; `null` pour une clé absente, nulle ou illisible. */
export function erreurDeEtat(valeurs: unknown): ErreurEtat | null {
  if (typeof valeurs !== "object" || valeurs === null || !("erreur" in valeurs)) return null;
  const brute = valeurs.erreur;
  if (typeof brute !== "object" || brute === null) return null;
  const { classe, message } = brute as Record<string, unknown>;
  if (!estClasse(classe) || typeof message !== "string") return null;
  const { reessayable, remise_a: remise } = brute as Record<string, unknown>;
  return {
    classe,
    message,
    reessayable: typeof reessayable === "boolean" ? reessayable : CLASSES[classe].reessayer,
    remise_a: typeof remise === "string" ? remise : null,
  };
}

const MESSAGE_MAX = 300;

/** Classe une erreur de transport du flux, quand l'agent n'a posé aucun état `erreur`. */
export function erreurDeFlux(erreur: unknown): ErreurEtat {
  const texte = erreur instanceof Error ? erreur.message : typeof erreur === "string" ? erreur : "";
  if (/failed to fetch|networkerror|load failed|econnrefused|network request failed/i.test(texte)) {
    return {
      classe: "reseau",
      message: "Le serveur de l'agent ne répond pas.",
      reessayable: true,
      remise_a: null,
    };
  }
  return {
    classe: "inconnue",
    message: texte.slice(0, MESSAGE_MAX),
    reessayable: true,
    remise_a: null,
  };
}

/** L'erreur à montrer : celle de l'état si elle existe, sinon celle du flux, classée. */
export function erreurAffichee(sources: { etat: unknown; flux: unknown }): ErreurEtat | null {
  const deEtat = erreurDeEtat(sources.etat);
  if (deEtat) return deEtat;
  return sources.flux ? erreurDeFlux(sources.flux) : null;
}
