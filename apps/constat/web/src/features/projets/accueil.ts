import { classerFichierDepot } from "@/lib/depotPartout";
import {
  creerDepuisFichier,
  deposerSources,
  diagnostiquer,
  estFeuilleAChoisir,
  type CompteRenduDepot,
  type Controle,
  type FeuilleClasseur,
  type FicheProjet,
} from "@/lib/projets";

// Logique pure de l'accueil (spec 45) : liste de contrôle, actions permises, dépôt d'un fichier.

export type { Controle };

export const TOUT_EST_PRET = "Tout est prêt";

const EXTENSIONS = [".csv", ".tsv", ".xlsx", ".parquet"];

/** Tout est `ok` : un message ; sinon les contrôles à déplier (attention et erreur), dans l'ordre. */
export function resumerControles(controles: Controle[]): {
  message: string | null;
  deplies: Controle[];
  ok: Controle[];
  /** Ligne repliée qui nomme ce qui va bien, quand d'autres contrôles sont dépliés. */
  resumeOk: string | null;
} {
  const deplies = controles.filter((c) => c.etat !== "ok");
  const ok = controles.filter((c) => c.etat === "ok");
  return {
    message: deplies.length === 0 ? TOUT_EST_PRET : null,
    deplies,
    ok,
    resumeOk: deplies.length > 0 && ok.length > 0 ? ok.map((c) => c.libelle).join(", ") : null,
  };
}

/** Un contrôle requis en erreur bloque l'exemple et le dépôt. Une clé manquante ne bloque rien. */
export function etatDesActions(controles: Controle[]): {
  exemple: boolean;
  depot: boolean;
  raison: string | null;
} {
  const bloquant = controles.find((c) => c.requis && c.etat === "erreur");
  if (!bloquant) return { exemple: true, depot: true, raison: null };
  return {
    exemple: false,
    depot: false,
    raison: `${bloquant.libelle} : ${bloquant.detail} ${bloquant.remede}`
      .replace(/ +/g, " ")
      .trim(),
  };
}

export type EtatDiagnostic =
  | { statut: "ok"; controles: Controle[] }
  | { statut: "injoignable"; message: string; remede: string };

/** L'agent qui ne répond pas n'est pas un contrôle : c'est ici qu'on le constate. */
export async function chargerDiagnostic(): Promise<EtatDiagnostic> {
  try {
    return { statut: "ok", controles: await diagnostiquer() };
  } catch {
    return {
      statut: "injoignable",
      message: "L'agent ne répond pas",
      remede: "Lance l'agent (pnpm agent constat), puis réessaie.",
    };
  }
}

/** Ce qu'il reste à montrer sur le projet qu'un dépôt vient d'ouvrir. */
export interface SuiteDepot {
  avis?: string;
  /** Classeurs à plusieurs feuilles : le choix s'ouvre dans Sources. */
  feuilles?: { fichier: File; feuilles: FeuilleClasseur[] }[];
}

/** Les fichiers au format accepté, dans l'ordre : un compte rendu de `deposerSurAccueil` par fichier. */
export function fichiersAcceptes(fichiers: File[]): File[] {
  return fichiers.filter((fichier) => {
    const nom = fichier.name.toLowerCase();
    return EXTENSIONS.some((extension) => nom.endsWith(extension));
  });
}

/**
 * Le premier fichier accepté crée le projet (une seule action serveur, qui ne laisse aucun projet
 * s'il est refusé : on rejette alors avec sa raison) ; les suivants sont déposés dans ce projet,
 * leur refus figure dans `comptes`. Un classeur à plusieurs feuilles n'est pas un refus.
 */
export async function deposerSurAccueil(
  fichiers: File[],
): Promise<{ projet: FicheProjet; comptes: CompteRenduDepot[] }> {
  const [premier, ...suivants] = fichiersAcceptes(fichiers);
  if (!premier) {
    throw new Error("Format non pris en charge. Dépose un fichier .csv, .tsv, .xlsx ou .parquet.");
  }
  const { projet, source } = await creerDepuisFichier(premier);
  const compte: CompteRenduDepot = estFeuilleAChoisir(source)
    ? {
        fichier: premier.name,
        ajoute: false,
        message: "feuilles à choisir",
        feuilles: source.feuilles,
      }
    : { fichier: premier.name, ajoute: true, message: "ajouté" };
  const autres = suivants.length > 0 ? await deposerSources(projet.id, suivants) : [];
  return { projet, comptes: [compte, ...autres] };
}

/** « notice.pdf refusé : … » : un format que `fichiersAcceptes` a écarté est dit, pas oublié. */
function avisFormatEcarte(nom: string): string {
  const document = classerFichierDepot(nom, "projet").action === "document";
  return `${nom} refusé : format non pris en charge ici${document ? ", ajoute-le dans Connaissances" : ""}.`;
}

/** Ce qu'il reste à montrer après `deposerSurAccueil` : refus et feuilles à choisir (spec 45). */
export function suiteDeDepotAccueil(fichiers: File[], comptes: CompteRenduDepot[]): SuiteDepot {
  const acceptes = fichiersAcceptes(fichiers);
  const ecartes = fichiers.filter((f) => !acceptes.includes(f));
  const feuilles = comptes.flatMap((c, i) => {
    const fichier = acceptes[i];
    return c.feuilles && fichier ? [{ fichier, feuilles: c.feuilles }] : [];
  });
  const refus = comptes.filter((c) => !c.ajoute && !c.feuilles);
  const avis = [
    ...refus.map((c) => `${c.fichier} refusé : ${c.message}`),
    ...ecartes.map((f) => avisFormatEcarte(f.name)),
    ...(feuilles.length > 0 ? ["Choisis les feuilles à importer dans Sources."] : []),
  ].join(" ");
  return { avis: avis || undefined, feuilles };
}
