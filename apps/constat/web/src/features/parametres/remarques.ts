/** Constats d'inférence au dépôt (spec 39) : fonctions pures du volet « Ce que le code a remarqué ». */

export type GenreRemarque =
  "constante" | "vide" | "quasi_unique" | "doublons" | "dependance" | "derivee";

export interface Remarque {
  id: string;
  genre: GenreRemarque;
  texte: string;
}

/** Forme minimale d'un profil de source, compatible avec un profil d'avant la spec 39. */
export interface ProfilRemarques {
  colonnes?: {
    nom: string;
    alertes?: string[];
    type_semantique?: string | null;
  }[];
  lignes_en_double?: number;
  dependances?: { de: string; vers: string }[];
  derivees?: { colonne: string; formule: string }[];
  inference_partielle?: boolean;
}

const TEXTES_ALERTES: Record<"constante" | "vide" | "quasi_unique", (nom: string) => string> = {
  constante: (nom) => `Colonne « ${nom} » constante (une seule valeur).`,
  vide: (nom) => `Colonne « ${nom} » vide (aucune valeur).`,
  quasi_unique: (nom) => `Colonne « ${nom} » presque unique (plus de 95 % de valeurs distinctes).`,
};

const LIBELLES_TYPES_SEMANTIQUES: Record<string, string> = {
  code_postal: "code postal",
  code_insee: "code INSEE",
  departement: "département",
  pays_iso: "pays ISO",
  siren: "SIREN",
  siret: "SIRET",
  iban: "IBAN",
  courriel: "courriel",
  telephone: "téléphone",
  url: "URL",
  pourcentage: "pourcentage",
  montant: "montant",
  annee: "année",
  mois: "mois",
  identifiant: "identifiant",
  booleen_texte: "booléen texte",
  latitude: "latitude",
  longitude: "longitude",
};

function estAlerteConnue(alerte: string): alerte is keyof typeof TEXTES_ALERTES {
  return alerte in TEXTES_ALERTES;
}

/** Libellé en clair d'un type sémantique (spec 39), ou `null` sans type. */
export function libelleTypeSemantique(type: string | null | undefined): string | null {
  if (!type) return null;
  return LIBELLES_TYPES_SEMANTIQUES[type] ?? type.replaceAll("_", " ");
}

/** Liste les constats relevés au dépôt sur une source, chacun avec un identifiant stable et unique. */
export function remarquesDeSource(profil: ProfilRemarques): Remarque[] {
  const remarques: Remarque[] = [];
  const vus = new Map<string, number>();

  function ajouter(baseId: string, genre: GenreRemarque, texte: string) {
    const compte = (vus.get(baseId) ?? 0) + 1;
    vus.set(baseId, compte);
    const id = compte === 1 ? baseId : `${baseId}#${compte}`;
    remarques.push({ id, genre, texte });
  }

  for (const colonne of profil.colonnes ?? []) {
    for (const alerte of colonne.alertes ?? []) {
      if (!estAlerteConnue(alerte)) continue;
      ajouter(`alerte:${alerte}:${colonne.nom}`, alerte, TEXTES_ALERTES[alerte](colonne.nom));
    }
  }

  const doublons = profil.lignes_en_double ?? 0;
  if (doublons > 0) {
    const texte = doublons === 1 ? "1 ligne en double." : `${doublons} lignes en double.`;
    ajouter("doublons", "doublons", texte);
  }

  for (const dep of profil.dependances ?? []) {
    ajouter(
      `dependance:${dep.de}->${dep.vers}`,
      "dependance",
      `« ${dep.de} » détermine « ${dep.vers} » (hiérarchie possible).`,
    );
  }

  for (const der of profil.derivees ?? []) {
    const texte = der.formule.includes(der.colonne)
      ? `Colonne dérivée : ${der.formule}`
      : `Colonne dérivée « ${der.colonne} » : ${der.formule}`;
    ajouter(`derivee:${der.colonne}:${der.formule}`, "derivee", texte);
  }

  return remarques;
}

/** Retire le constat `id` et rend les autres dans le même ordre ; sans effet si `id` est inconnu. */
export function ignorer(remarques: Remarque[], id: string): Remarque[] {
  return remarques.filter((r) => r.id !== id);
}
