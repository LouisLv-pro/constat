// Spec 71 : un rejeu qui lit une source archivée (ou dont `lignes.json` est illisible) rend
// `requete_en_echec` avec un refus fixe de la couche agent, écrit pour le modèle (« Refusé : »,
// consigne). L'interface rédige son propre texte à partir de ce refus. Les autres échecs gardent
// leur forme « La requête « … » a échoué : … ».

const PREFIXE_REFUS = "Refusé : ";
/** Début de `LIGNES_ILLISIBLES` (`projets.py`), sans « Refusé : ». */
const DEBUT_LIGNES_ILLISIBLES = "L'état des sources de ce projet (lignes.json)";
/** `requetes.refus_archivee` : la table est le nom de son profil. */
const SOURCE_ARCHIVEE = /^Refusé : la source (.+?) est archivée/;

export function texteRequeteEnEchec(analyse: string, message: string): string {
  const archivee = SOURCE_ARCHIVEE.exec(message);
  if (archivee) {
    return `Rejeu arrêté : la source « ${archivee[1]} » est archivée. Désarchive-la pour rejouer.`;
  }
  const sansPrefixe = message.startsWith(PREFIXE_REFUS)
    ? message.slice(PREFIXE_REFUS.length)
    : message;
  if (sansPrefixe.startsWith(DEBUT_LIGNES_ILLISIBLES)) return sansPrefixe;
  return `La requête « ${analyse} » a échoué : ${message}`;
}
