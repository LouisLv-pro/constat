// Spec 53 : l'archive du projet arrive en base64 et se télécharge par un `Blob`, jamais écrite
// ailleurs que par le navigateur.

/** Octets d'un contenu en base64 ; lève si le texte n'est pas du base64 valide. */
export function octetsDepuisBase64(contenu: string): Uint8Array<ArrayBuffer> {
  const binaire = atob(contenu);
  const octets = new Uint8Array(binaire.length);
  for (let i = 0; i < binaire.length; i += 1) octets[i] = binaire.charCodeAt(i);
  return octets;
}

/** Nom de fichier sûr pour un téléchargement : pas de chemin, pas de caractère de contrôle. */
export function nomFichierSur(nom: string, parDefaut: string): string {
  const net = nom
    .replace(/[\\/]/g, "_")
    .replace(/\p{Cc}/gu, "")
    .trim();
  return net === "" || net === "." || net === ".." ? parDefaut : net;
}

/** Phrase de compte rendu d'un export : nombre de fiches et rappel « sans les données ». */
export function libelleExportProjet(fiches: number): string {
  const nombre = `${fiches} ${fiches === 1 ? "fiche exportée" : "fiches exportées"}`;
  return `${nombre}, sans les données.`;
}
