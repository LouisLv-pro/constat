// Spec 35 et 51 : sections d'un document et passage visé depuis un support. Fonctions pures.
import type { PassageDocument } from "@/lib/projets";

export interface SectionDocument {
  /** Titre de la section ; vide pour les passages sans titre. */
  section: string;
  numeros: number[];
}

/** Passages regroupés par section, dans l'ordre du document (une section revenue se regroupe). */
export function sectionsDuDocument(passages: PassageDocument[]): SectionDocument[] {
  const sections: SectionDocument[] = [];
  const parTitre = new Map<string, SectionDocument>();
  for (const passage of passages) {
    let groupe = parTitre.get(passage.section);
    if (!groupe) {
      groupe = { section: passage.section, numeros: [] };
      parTitre.set(passage.section, groupe);
      sections.push(groupe);
    }
    groupe.numeros.push(passage.n);
  }
  return sections;
}

/** « passage 3 », « passages 3 et 4 », « passages 3, 5 et 9 ». */
export function libelleNumeros(numeros: number[]): string {
  if (numeros.length === 0) return "";
  const debut = numeros.length === 1 ? "passage" : "passages";
  if (numeros.length === 1) return `${debut} ${numeros[0]}`;
  const dernier = numeros[numeros.length - 1];
  return `${debut} ${numeros.slice(0, -1).join(", ")} et ${dernier}`;
}

export type VisePassage =
  | { etat: "aucun" }
  | { etat: "trouve"; passage: number; section: string }
  | { etat: "absent"; passage: number };

/** Ce que la fiche dit du passage visé : sa section, ou qu'il n'existe plus (document redéposé). */
export function visePassage(passages: PassageDocument[], passage: number | null): VisePassage {
  if (passage === null) return { etat: "aucun" };
  const trouve = passages.find((p) => p.n === passage);
  return trouve
    ? { etat: "trouve", passage, section: trouve.section }
    : { etat: "absent", passage };
}
