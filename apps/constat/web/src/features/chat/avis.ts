/**
 * Logique pure de saisie d'un avis pouce haut / pouce bas (spec 32).
 *
 * Un pouce haut part aussitôt avec un motif vide. Un pouce bas ouvre le champ du motif et exige
 * entre 1 et `MAX_MOTIF` caractères (après rognage) avant tout envoi.
 */

export type Avis = "haut" | "bas";

export interface AvisEnvoye {
  avis: Avis;
  motif: string;
}

export interface SaisieAvis {
  choisir: (avis: Avis) => void | Promise<void>;
  motifOuvert: () => boolean;
  saisir: (motif: string) => void;
  valider: () => Promise<boolean>;
  annuler: () => void;
}

/** Longueur maximale du motif imposée par l'agent (`journal.MAX_MOTIF_AVIS`). */
export const MAX_MOTIF = 300;

/** Message de validation côté interface pour le motif d'un avis bas, ou `null` s'il est valide. */
export function erreurMotifAvis(motif: string): string | null {
  const propre = motif.trim();
  if (propre.length === 0) return "Indique un motif pour cet avis.";
  if (propre.length > MAX_MOTIF) {
    return `Le motif tient en ${MAX_MOTIF} caractères au plus.`;
  }
  return null;
}

/**
 * Crée une machine d'état pure pour un avis.
 * - `choisir("haut")` envoie tout de suite `{ avis: "haut", motif: "" }`.
 * - `choisir("bas")` ouvre le motif sans rien envoyer.
 * - `valider()` refuse sans motif valide (rend `false`) ; sinon envoie `{ avis: "bas", motif }`
 *   (motif rogné), ferme le motif et rend `true`. En cas d'échec de `envoyer`, le motif reste
 *   ouvert pour laisser corriger ou réessayer.
 * - `annuler()` ferme le motif sans rien envoyer.
 */
export function creerAvis(envoyer: (avis: AvisEnvoye) => unknown): SaisieAvis {
  let ouvert = false;
  let motif = "";
  let enCours = false;

  return {
    async choisir(avis: Avis): Promise<void> {
      if (enCours) return;
      if (avis === "bas") {
        ouvert = true;
        return;
      }
      ouvert = false;
      motif = "";
      enCours = true;
      try {
        await envoyer({ avis: "haut", motif: "" });
      } finally {
        enCours = false;
      }
    },

    motifOuvert(): boolean {
      return ouvert;
    },

    saisir(valeur: string): void {
      motif = valeur;
    },

    async valider(): Promise<boolean> {
      if (!ouvert || enCours) return false;
      const propre = motif.trim();
      if (propre.length === 0 || propre.length > MAX_MOTIF) return false;
      enCours = true;
      try {
        await envoyer({ avis: "bas", motif: propre });
        ouvert = false;
        motif = "";
        return true;
      } finally {
        enCours = false;
      }
    },

    annuler(): void {
      if (enCours) return;
      ouvert = false;
      motif = "";
    },
  };
}
