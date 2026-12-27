// Textes d'une version de support : quatre états, pas deux. Une version sans `rejeu.json`
// (le serveur refuse la lecture) n'est pas une erreur réseau, et un chargement n'est pas une absence.
import { ErreurProjet } from "@/lib/projets";

export type EtatTextes = "chargement" | "absent" | "erreur" | "ok";

/** Ce que `Support` garde d'une lecture : sa clé de version et son issue. */
export interface LectureTextes<T> {
  cle: string;
  valeur: T[] | null;
  /** Vrai quand le serveur n'a pas répondu : la version a peut-être des textes. */
  injoignable?: boolean;
}

export function etatTextes<T>(lu: LectureTextes<T> | null, cle: string): EtatTextes {
  if (lu === null || lu.cle !== cle) return "chargement";
  if (lu.valeur !== null) return "ok";
  return lu.injoignable ? "erreur" : "absent";
}

/** Une lecture échouée : réseau (`erreur`) ou refus du serveur, version sans textes (`absent`). */
export function injoignable(echec: unknown): boolean {
  return echec instanceof ErreurProjet ? echec.injoignable : true;
}

/** Phrase sous le bouton « Relire ce support », ou `null` quand la relecture est possible. */
export function messageRelectureIndisponible(etat: EtatTextes): string | null {
  switch (etat) {
    case "ok":
      return null;
    case "chargement":
      return "Lecture des textes de cette version.";
    case "erreur":
      return "Les textes de cette version n'ont pas pu être lus. Vérifie que le serveur de l'agent tourne, puis rouvre la version.";
    case "absent":
      return "Cette version n'a pas de textes enregistrés : elle ne peut pas être relue.";
  }
}
