// Spec 30 : logique pure des requêtes certifiées (fiche de certification, retrait, relance).

import type { EtatRequeteCertifiee } from "@/lib/projets";
import { creerSuppression, type Confirmation, type Suppression } from "@/lib/suppression";
import { messageErreur } from "@/lib/ui";

/** Plafond serveur pour la question d'une requête certifiée. */
export const MAX_QUESTION_CERTIFIEE = 300;

export interface MessageFil {
  type: string;
  content: unknown;
}

export interface EtatCertification {
  ouverte: boolean;
  erreur: string | null;
  enCours: boolean;
}

export interface Certification {
  ouvrir: (analyse: string, messages: MessageFil[]) => void;
  question: () => string;
  modifier: (texte: string) => void;
  valider: () => Promise<void>;
  annuler: () => void;
  etat: () => EtatCertification;
}

export type Retrait<T> = Suppression<T>;

function texteDuContenu(contenu: unknown): string {
  if (typeof contenu === "string") return contenu;
  if (!Array.isArray(contenu)) return "";
  return contenu
    .map((bloc: unknown) =>
      typeof bloc === "object" &&
      bloc !== null &&
      "type" in bloc &&
      bloc.type === "text" &&
      "text" in bloc &&
      typeof bloc.text === "string"
        ? bloc.text
        : "",
    )
    .join("");
}

/**
 * Texte du dernier message de l'utilisateur dans la conversation, coupé à 300 caractères
 * (le plafond du serveur). Chaîne vide sans message utilisateur.
 */
export function questionAPreremplir(messages: readonly MessageFil[]): string {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const message = messages[i];
    if (message?.type === "human") {
      return texteDuContenu(message.content).trim().slice(0, MAX_QUESTION_CERTIFIEE);
    }
  }
  return "";
}

/**
 * Contrôleur de la fiche « Certifier ». Rien n'est envoyé avant `valider` ; une question vide ou
 * trop longue reste dans la fiche avec son erreur ; un refus serveur garde la fiche ouverte et la
 * saisie intacte ; une seconde validation pendant l'envoi est ignorée.
 */
export function creerCertification(
  envoyer: (analyse: string, question: string) => Promise<unknown>,
): Certification {
  let analyseCourante: string | null = null;
  let texte = "";
  let ouverte = false;
  let erreur: string | null = null;
  let enCours = false;

  return {
    ouvrir(analyse, messages) {
      analyseCourante = analyse;
      texte = questionAPreremplir(messages);
      ouverte = true;
      erreur = null;
      enCours = false;
    },
    question: () => texte,
    modifier(nouveau) {
      texte = nouveau;
    },
    annuler() {
      ouverte = false;
      analyseCourante = null;
      erreur = null;
    },
    async valider() {
      if (!ouverte || analyseCourante === null || enCours) return;
      const propre = texte.trim();
      if (propre.length === 0) {
        erreur = "Saisis une question avant de certifier cette analyse.";
        return;
      }
      if (texte.length > MAX_QUESTION_CERTIFIEE) {
        erreur = `La question doit compter au plus ${MAX_QUESTION_CERTIFIEE} caractères.`;
        return;
      }
      enCours = true;
      erreur = null;
      try {
        await envoyer(analyseCourante, propre);
        ouverte = false;
        analyseCourante = null;
        erreur = null;
      } catch (e) {
        erreur = messageErreur(e) || "Certification refusée.";
      } finally {
        enCours = false;
      }
    },
    etat: () => ({ ouverte, erreur, enCours }),
  };
}

/** La raison d'une requête `cassee`, ou `null` pour tout autre état (y compris sans `etat`). */
export function raisonDeLaRequete(requete: {
  etat?: EtatRequeteCertifiee;
  raison?: string;
}): string | null {
  return requete.etat === "cassee" ? requete.raison || "Raison inconnue." : null;
}

/** Vrai pour toute analyse présente dans la liste des requêtes certifiées, même `cassee`. */
export function estCertifiee(requetes: readonly { id: string }[], idAnalyse: string): boolean {
  return requetes.some((requete) => requete.id === idAnalyse);
}

/** Texte de la boîte de confirmation d'un retrait : nomme l'id et rappelle que l'analyse reste. */
export function confirmationRetrait(requete: { id: string }): Confirmation {
  return {
    titre: `Retirer la certification de « ${requete.id} » ?`,
    perte:
      "La requête ne sera plus relancée au dépôt ni reprise en exemple par l'agent. L'analyse calculée reste dans le projet.",
  };
}

/** Confirmation d'un retrait : rien n'est retiré avant `confirmer`, qui n'appelle `retirer` qu'une fois. */
export function creerRetrait<T>(
  retirer: (requete: T) => unknown,
  surChangement?: () => void,
): Retrait<T> {
  return creerSuppression(retirer, surChangement);
}

/** Résumé lisible d'une relance : « 4 requêtes certifiées relancées, 1 cassée ». */
export function resumeRelance(
  relancees: readonly { id: string; etat: EtatRequeteCertifiee }[],
): string {
  if (relancees.length === 0) return "";
  const aJour = relancees.filter((r) => r.etat === "a_jour").length;
  const cassees = relancees.filter((r) => r.etat === "cassee").length;
  const aRelancer = relancees.filter((r) => r.etat === "a_relancer").length;

  const parties: string[] = [];
  if (aJour > 0) {
    parties.push(
      aJour === 1 ? "1 requête certifiée relancée" : `${aJour} requêtes certifiées relancées`,
    );
  }
  if (cassees > 0) {
    if (parties.length === 0) {
      parties.push(
        cassees === 1 ? "1 requête certifiée cassée" : `${cassees} requêtes certifiées cassées`,
      );
    } else {
      parties.push(cassees === 1 ? "1 cassée" : `${cassees} cassées`);
    }
  }
  if (aRelancer > 0) {
    if (parties.length === 0) {
      parties.push(
        aRelancer === 1
          ? "1 requête certifiée à relancer"
          : `${aRelancer} requêtes certifiées à relancer`,
      );
    } else {
      parties.push(`${aRelancer} à relancer`);
    }
  }
  return parties.join(", ");
}
