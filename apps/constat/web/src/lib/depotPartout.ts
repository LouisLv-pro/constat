import {
  ajouterDocument,
  deposerSources,
  type CompteRenduDepot,
  type CompteRenduQualite,
  type FeuilleClasseur,
} from "@/lib/projets";

// Spec 49, « Dépôt partout » : un fichier lâché n'importe où dans la fenêtre est classé ici. Dans un
// projet il est joint au message (spec 91) ; le sélecteur de la palette et de l'état vide le
// dépose par les mêmes fonctions que les boutons (`deposerSources`, `ajouterDocument`). Aucun
// contrôle de format ou de taille n'est refait : le serveur refuse, on rend sa raison. Seule la
// reconnaissance de l'extension est locale, pour dire au survol ce qui va se passer.

export const EXTENSIONS_SOURCES = [".csv", ".tsv", ".xlsx", ".parquet"] as const;
export const EXTENSIONS_DOCUMENTS = [".md", ".txt", ".pdf", ".pptx", ".docx"] as const;

export type EndroitDepot = "accueil" | "projet";
export type ActionDepot = "creer_projet" | "source" | "document" | "refuser";
export type DestinationDepot = "source" | "document" | "refuse";

export const LIBELLE_CREER_PROJET = "Créer un projet avec ce fichier";
export const LIBELLE_SOURCE = "Déposer comme source";
export const LIBELLE_DOCUMENT = "Ajouter à la base de connaissances";
export const LIBELLE_REFUS = "Format non pris en charge";
export const LIBELLE_JOINDRE = "Joindre au message";

export interface ClassementFichier {
  action: ActionDepot;
  libelle: string;
  accepte: boolean;
}

export interface EtatVoileDepot {
  libelle: string;
  accepte: boolean;
}

export interface CompteRenduDepotPartout {
  fichier: string;
  destination: DestinationDepot;
  ajoute: boolean;
  message: string;
  table?: string;
  compteRendu?: CompteRenduQualite;
  feuilles?: FeuilleClasseur[];
}

export interface ResultatDepotPartout {
  comptes: CompteRenduDepotPartout[];
  /** Un fichier lâché n'est jamais joint au message : toujours vide. */
  piecesJointes: readonly never[];
}

function extension(nom: string): string {
  const point = nom.lastIndexOf(".");
  return point < 0 ? "" : nom.slice(point).toLowerCase();
}

const estSource = (nom: string) =>
  (EXTENSIONS_SOURCES as readonly string[]).includes(extension(nom));
const estDocument = (nom: string) =>
  (EXTENSIONS_DOCUMENTS as readonly string[]).includes(extension(nom));

const REFUS: ClassementFichier = { action: "refuser", libelle: LIBELLE_REFUS, accepte: false };

export function classerFichierDepot(nomFichier: string, endroit: EndroitDepot): ClassementFichier {
  if (estSource(nomFichier)) {
    return endroit === "accueil"
      ? { action: "creer_projet", libelle: LIBELLE_CREER_PROJET, accepte: true }
      : { action: "source", libelle: LIBELLE_SOURCE, accepte: true };
  }
  // Sur l'accueil, `creer_depuis_fichier` (spec 45) n'accepte que des fichiers de données.
  if (endroit === "projet" && estDocument(nomFichier)) {
    return { action: "document", libelle: LIBELLE_DOCUMENT, accepte: true };
  }
  return REFUS;
}

/** Texte du voile pendant le survol. Dans un projet, le fichier est joint au message (spec 91). */
export function decrireVoileDepot(
  nomsFichiers: readonly string[],
  endroit: EndroitDepot,
): EtatVoileDepot {
  const noms = nomsFichiers.filter((nom) => nom !== "");
  // Pendant `dragover`, certains navigateurs ne donnent pas encore les noms.
  if (noms.length === 0) {
    return {
      libelle: endroit === "accueil" ? LIBELLE_CREER_PROJET : LIBELLE_JOINDRE,
      accepte: true,
    };
  }
  if (!noms.some((nom) => classerFichierDepot(nom, endroit).accepte)) {
    return { libelle: LIBELLE_REFUS, accepte: false };
  }
  return { libelle: endroit === "accueil" ? LIBELLE_CREER_PROJET : LIBELLE_JOINDRE, accepte: true };
}

const EXTENSION_PAR_TYPE: Record<string, string> = {
  "text/csv": ".csv",
  "text/tab-separated-values": ".tsv",
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
  "application/pdf": ".pdf",
  "text/markdown": ".md",
  "text/plain": ".txt",
  "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
};

/**
 * Pendant `dragover`, le navigateur cache les noms mais donne le type MIME. Rend un nom d'après le
 * type quand il est connu, un nom sans extension reconnue pour un type étranger (`.zip`, image), et
 * un nom vide quand le type est vide (`.parquet`, `.csv` sous Windows) : le voile reste alors neutre.
 */
export function nomsDepuisTypes(types: readonly string[]): string[] {
  return types.map((type) =>
    type === "" ? "" : `fichier${EXTENSION_PAR_TYPE[type] ?? ".inconnu"}`,
  );
}

/** Dépose un à un ; un refus (extension ou serveur) n'arrête pas les suivants et ne lève pas. */
export async function deposerFichiersPartout(
  projet: string,
  fichiers: readonly File[],
  // Un dépôt pendant un tour est permis : la source sera dans la tête au tour suivant.
  _options?: { tourEnCours?: boolean },
): Promise<ResultatDepotPartout> {
  const comptes: CompteRenduDepotPartout[] = [];
  for (const fichier of fichiers) {
    const { action } = classerFichierDepot(fichier.name, "projet");
    if (action === "source") {
      const [rendu] = await deposerSources(projet, [fichier]);
      const compte: CompteRenduDepot = rendu ?? {
        fichier: fichier.name,
        ajoute: false,
        message: "Fichier refusé.",
      };
      comptes.push({ ...compte, destination: "source" });
    } else if (action === "document") {
      try {
        await ajouterDocument(projet, fichier);
        comptes.push({
          fichier: fichier.name,
          destination: "document",
          ajoute: true,
          message: "ajouté",
        });
      } catch (e) {
        comptes.push({
          fichier: fichier.name,
          destination: "document",
          ajoute: false,
          message: e instanceof Error ? e.message : "Fichier refusé.",
        });
      }
    } else {
      comptes.push({
        fichier: fichier.name,
        destination: "refuse",
        ajoute: false,
        message: LIBELLE_REFUS,
      });
    }
  }
  return { comptes, piecesJointes: [] };
}
