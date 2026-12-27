/** Délai avant de libérer l'adresse d'un fichier : le navigateur lit le blob après le clic. */
export const DELAI_REVOCATION_MS = 1000;

/** Télécharge un blob sous ce nom ; l'adresse temporaire n'est libérée qu'après un délai. */
export function telechargerBlob(blob: Blob, nom: string): void {
  const adresse = URL.createObjectURL(blob);
  const lien = document.createElement("a");
  lien.href = adresse;
  lien.download = nom;
  lien.click();
  window.setTimeout(() => URL.revokeObjectURL(adresse), DELAI_REVOCATION_MS);
}
