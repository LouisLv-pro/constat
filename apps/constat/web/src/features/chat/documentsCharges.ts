// Spec 35 : l'étape « Documents chargés » de la conversation dit, pour chaque document donné au
// modèle, son titre et comment il a été retenu (cité ou joint par l'utilisateur, ou choisi par Jev).
import type { DocumentQueueDetail, PassageQueueDetail } from "./detailTour";

export interface DocumentCharge {
  id: string;
  titre: string;
  /** Texte d'origine, `null` quand le relevé du tour ne la donne pas (fil ancien). */
  origine: string | null;
  /** « passages 3 (Résultats), 7 », `null` quand le relevé ne nomme aucun passage. */
  passages: string | null;
}

/** « passage 3 (Résultats) », « passages 3 (Résultats), 7 » ; `null` sans passage. */
export function libellePassagesCharges(
  passages: readonly PassageQueueDetail[] | undefined,
): string | null {
  if (!passages || passages.length === 0) return null;
  const noms = passages.map((p) => (p.section ? `${p.numero} (${p.section})` : String(p.numero)));
  return `${passages.length === 1 ? "passage" : "passages"} ${noms.join(", ")}`;
}

/**
 * La réponse porte-t-elle l'étape « Documents chargés » ? Seulement si elle est celle du dernier
 * tour : au début d'un tour, la dernière réponse est encore celle du tour d'avant.
 */
export function reponseDuDernierTour(tourDeLaReponse: number, nombreTours: number): boolean {
  return nombreTours > 0 && tourDeLaReponse === nombreTours - 1;
}

export function libelleOrigineCharge(origine: string): string | null {
  if (origine === "mention") return "cité par toi";
  if (origine === "piece") return "joint par toi";
  if (origine === "jev") return "choisi automatiquement";
  return null;
}

/**
 * Les documents chargés pour le dernier tour : les ids de l'état font foi, le relevé du tour
 * (`detail_du_tour.queue.documents`) donne l'origine. Un document supprimé du projet garde son id
 * en guise de titre. Les passages viennent du relevé du tour, quand il les donne.
 */
export function documentsCharges({
  ids,
  detail,
  documents,
}: {
  ids: readonly string[] | undefined;
  detail: readonly DocumentQueueDetail[] | undefined;
  documents: readonly { id: string; titre: string }[];
}): DocumentCharge[] {
  const origines = new Map((detail ?? []).map((d) => [d.id, d.origine]));
  const passages = new Map((detail ?? []).map((d) => [d.id, d.passages]));
  const liste = ids ?? (detail ?? []).map((d) => d.id);
  return liste.map((id) => ({
    id,
    titre: documents.find((d) => d.id === id)?.titre ?? id,
    origine: origines.has(id) ? (libelleOrigineCharge(origines.get(id) ?? "") ?? null) : null,
    passages: libellePassagesCharges(passages.get(id)),
  }));
}
