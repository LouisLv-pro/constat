// Test d'une clé de modèle ou d'une connexion (specs 33 et 34) : libellés et états communs.
import type { EtatCleModele, ResultatTestCle } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";

export interface StatutTest {
  etat: EtatCleModele | "refuse";
  teste_le: string | null;
  message: string;
}

export const LIBELLES_ETAT: Record<EtatCleModele | "refuse", string> = {
  prete: "Prête",
  refusee: "Refusée",
  erreur: "Erreur",
  non_testee: "Non testée",
  refuse: "Refusée",
};

export function formaterDateControle(iso: string | null): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat("fr-FR", {
    dateStyle: "short",
    timeStyle: "short",
  }).format(date);
}

/** Statut gardé après un test réussi côté transport (la clé peut être prête, refusée ou en erreur). */
export function statutDuResultat(resultat: ResultatTestCle): StatutTest {
  return { etat: resultat.etat, teste_le: resultat.teste_le, message: resultat.message };
}

/** Statut gardé quand le test n'a pas pu partir (serveur injoignable, réponse inattendue). */
export function statutDEchec(echec: unknown, maintenant: Date = new Date()): StatutTest {
  return { etat: "erreur", teste_le: maintenant.toISOString(), message: messageErreur(echec) };
}

/** Phrase annoncée à la fin d'un test : « nom : État. message ». */
export function annonceDuTest(nom: string, statut: StatutTest): string {
  const base = `${nom} : ${LIBELLES_ETAT[statut.etat]}.`;
  return statut.message ? `${base} ${statut.message}` : base;
}
