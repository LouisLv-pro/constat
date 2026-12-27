// Date de péremption d'un document (spec 22, partie D) : le fichier l'écrit en date-heure ISO 8601
// à décalage (`2026-12-31T00:00:00Z`), mais la fiche du serveur la rend en date (`AAAA-MM-JJ`).
// Les deux formes sont acceptées. Le champ de l'interface saisit une date et l'envoie telle quelle.

const DATE_EN_TETE = /^(\d{4}-\d{2}-\d{2})(?:$|T)/;

/**
 * Valeur du champ date : la partie date de `stale_after`, sans conversion de fuseau (la date
 * écrite est celle qu'on a saisie). Vide si la valeur manque ou ne se lit pas.
 */
export function dateDePeremption(valeur: string | null | undefined): string {
  return DATE_EN_TETE.exec(valeur?.trim() ?? "")?.[1] ?? "";
}
