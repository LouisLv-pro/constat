import { Client } from "@langchain/langgraph-sdk";
import { AGENT_URL, ASSISTANT_ASSISTANT_ID, PROJET_ASSISTANT_ID } from "@/lib/agent";
import { messageEchecAssistant } from "@/lib/cles";
import {
  ecrireHorsDeLaFile,
  estGeste,
  estLecture,
  lireHorsDeLaFile,
  neRetientPasLesLectures,
  tableauLu,
} from "@/lib/lecture";
import type {
  CompteursJournal,
  EvenementJournal,
  LectureJournal,
} from "@/features/parametres/journal";
import type {
  ComparaisonVersions,
  DiffAnalyse,
  DiffTexte,
  EtatTexte,
  StructureComparaison,
} from "@/features/support/comparaison";
import type { PropositionImport } from "@/features/parametres/relectureImport";
import type {
  AvertissementAnalyse,
  CitationPreuve,
  ConfianceSupport,
  ConstatSens,
  Eclairage,
  LigneTableau,
  NatureSens,
  PreuveTexte,
  ProvenanceSupport,
  Reserve,
} from "@/features/support/preuves";
import type { TexteARevoir } from "@/features/support/textesARevoir";
import type { Composition, Graphique, LectureSupport } from "@/features/visionneuse/types";
import type { OrigineVersion } from "@/features/support/versions";

// Seul fichier qui appelle le graphe `projet` (décision 0002) : une exécution sans fil,
// sans état gardé côté serveur. Aucune règle métier ici, tout est dans `projets.py`.

export interface FicheProjet {
  id: string;
  nom: string;
  cree_le: string;
  /** Projet d'exemple livré avec l'agent (spec 45). */
  exemple?: boolean;
  /** Modèle retenu pour le projet (spec 33), absent s'il n'y en a pas. */
  modele?: string | null;
  /** Projet sensible (spec 34) : présent seulement après le premier appel à `definir_sensibilite`. */
  sensible?: boolean;
  /** Spec 46 : présents seulement une fois écrits ; lire `?? false`. */
  epingle?: boolean;
  archive?: boolean;
  /** Décision 0020 : clé d'ordre base 62 d'un projet épinglé, absente tant qu'il n'est pas déplacé. */
  ordre?: string;
  /** Spec 69 : rendus par `lister` seulement (pas par `ouvrir`, `renommer` ni `definir_etat`). */
  nb_supports?: number;
  derniere_activite?: string;
}

/** Spec 70, décision 0020 : état d'une ligne de la barre, fusionné par `ouvrir` (`lignes.json`). */
export interface EtatLigne {
  epingle?: boolean;
  archive?: boolean;
  ordre?: string;
}

/** Un contrôle du diagnostic (spec 45), calculé par le code de l'agent. */
export interface Controle {
  id: string;
  libelle: string;
  etat: "ok" | "attention" | "erreur";
  detail: string;
  remede: string;
  requis: boolean;
  /** Traçage LangSmith actif : porté par le seul contrôle des traces. */
  tracage_langsmith?: boolean;
}

/** Sens d'une colonne `nombre` : une hausse est-elle bonne ? */
export type Polarite =
  "HIGHER_IS_BETTER" | "LOWER_IS_BETTER" | "TARGET_BASED" | "NEUTRAL_CATEGORICAL";

/** Type métier d'une colonne inféré au dépôt (spec 39). */
export type TypeSemantique =
  | "code_postal"
  | "code_insee"
  | "departement"
  | "pays_iso"
  | "siren"
  | "siret"
  | "iban"
  | "courriel"
  | "telephone"
  | "url"
  | "pourcentage"
  | "montant"
  | "annee"
  | "mois"
  | "identifiant"
  | "booleen_texte"
  | "latitude"
  | "longitude";

/** Alerte de colonne sans information relevée au dépôt (spec 39). */
export type AlerteColonne = "constante" | "vide" | "quasi_unique";

/** Dépendance fonctionnelle directe entre deux colonnes d'une source (spec 39). */
export interface DependanceProfil {
  de: string;
  vers: string;
}

/** Colonne numérique dérivée d'autres colonnes (spec 39). */
export interface DeriveeProfil {
  colonne: string;
  formule: string;
}

export interface ColonneProfil {
  nom: string;
  type: "nombre" | "texte" | "date" | "booleen";
  /** Colonnes `nombre` seulement ; `null` : pas encore classée. */
  polarite?: Polarite | null;
  /** La polarité vient d'une décision typée peu sûre : l'utilisateur doit la confirmer. */
  polarite_a_confirmer?: boolean;
  manquants: number;
  distincts: number;
  exemples?: string[];
  min?: number | string;
  max?: number | string;
  moyenne?: number;
  /** Colonnes `date` seulement (spec 25). */
  grain_temps?: "jour" | "semaine" | "mois" | "trimestre" | "annee";
  /** Type métier inféré au dépôt (spec 39) ; `null` si aucun. */
  type_semantique?: TypeSemantique | null;
  /** Alertes sur la colonne (spec 39). */
  alertes?: AlerteColonne[];
}

/** D'où vient une source convertie (spec 21) ; `feuille` est `null` pour un Parquet. */
export interface OrigineSource {
  format: "xlsx" | "parquet";
  feuille: string | null;
}

export interface Profil extends EtatLigne {
  table: string;
  /** Date ISO du dernier dépôt (spec 69 : dernière activité de la source). */
  depose_le?: string;
  fichier: string;
  lignes: number;
  colonnes: ColonneProfil[];
  /** La clé du contrat est-elle unique dans le dernier dépôt ? `null` sans clé. */
  cle_unique?: boolean | null;
  /** Présentes seulement pour une source venue d'un `.xlsx` ou d'un `.parquet` (spec 21). */
  origine?: OrigineSource;
  avertissements?: string[];
  /** Rendu par le dépôt seulement, jamais par `ouvrir` (spec 27). */
  compte_rendu?: CompteRenduQualite;
  /** Rendu par un dépôt à la main sur une source liée : son lien est retiré (spec 90). */
  lien_retire?: boolean;
  /** Nombre de lignes identiques à une autre (spec 39). */
  lignes_en_double?: number;
  /** Dépendances fonctionnelles directes entre colonnes (spec 39). */
  dependances?: DependanceProfil[];
  /** Colonnes numériques calculées à partir d'autres colonnes (spec 39). */
  derivees?: DeriveeProfil[];
  /** Vrai seulement quand le délai d'inférence a été dépassé (spec 39). */
  inference_partielle?: boolean;
}

/** Ce qu'une vérification a donné pour une source liée (spec 90). */
export interface SourceVerifiee {
  table: string;
  etat: "a_jour" | "actualisee" | "introuvable" | "acces_refuse" | "en_ecriture" | "refusee";
  /** Phrase à montrer ; vide pour `a_jour`. */
  message: string;
  /** Profil et compte rendu du redépôt, pour `actualisee` seulement. */
  source?: Profil;
}

/** Fichier du poste que suit chaque source liée, par nom de table (spec 90). */
export type LiensSources = Record<string, { chemin_fichier: string }>;

export interface FeuilleClasseur {
  nom: string;
  lignes: number;
  colonnes: number;
}

/** Réponse de `ajouter_source` quand un classeur a plusieurs feuilles : rien n'est écrit. */
export interface FeuilleAChoisir {
  etat: "feuille_a_choisir";
  feuilles: FeuilleClasseur[];
}

export type ResultatSource = Profil | FeuilleAChoisir;

export function estFeuilleAChoisir(resultat: ResultatSource): resultat is FeuilleAChoisir {
  return "etat" in resultat && resultat.etat === "feuille_a_choisir";
}

export type OrigineSkill = "integre" | "global" | "projet";
export type PorteeSkill = "global" | "projet";

/** Un skill, tel que `lister_skills` le rend (spec 18). */
export interface Skill {
  nom: string;
  description: string;
  origine: OrigineSkill;
  /** Actif pour le projet ouvert. */
  actif: boolean;
  /** Rendu par `lire_skill` seulement, absent de la liste. */
  consignes?: string;
}

/** `titre` : celui de la ligne (`lignes.json`) quand il a été renommé (spec 70). */
export interface FicheSupport extends EtatLigne {
  support: string;
  version: number;
  titre: string;
  diapositives: number;
  /** Spec 93 : pour un compte rendu seulement ; `pages` de `mise_en_page` : la limite demandée. */
  mise_en_page?: { forme: "compte_rendu"; pages: number | null };
  /** Spec 93 : nombre réel de pages du compte rendu. */
  pages?: number;
  avertissements: string[];
  /** Nombre de versions du support (présent dans la liste d'un projet ouvert). */
  versions?: number;
  /** Comment la version est née (specs 14, 15, 47) ; absent sur d'anciennes compositions. */
  origine?: OrigineVersion;
  /** Date-heure ISO 8601 UTC de publication (spec 47). */
  publie_le?: string;
  /** Id de l'automatisation d'un rejeu. */
  automatisation?: string;
  /** Textes saisis dont un nombre ne se retrouve dans aucune analyse (décision 0006). */
  textes_non_verifies?: TexteNonVerifie[];
  /** Niveau de confiance, preuves et provenance de la version (spec 29 ; absents avant la spec). */
  confiance?: ConfianceSupport;
  preuves?: PreuveTexte[];
  provenance?: ProvenanceSupport;
  /** Chiffres repris de documents (spec 51) ; absents s'il n'y en a aucun. */
  citations?: CitationPreuve[];
  /** Constats de sens (spec 31) ; absents de la fiche quand il n'y a aucun constat. */
  sens?: ConstatSens[];
  /** Spec 74 : réserves et éclairages, calculés à la lecture (`fiche_lisible`). */
  reserves?: Reserve[];
  eclairages?: Eclairage[];
}

export interface TexteNonVerifie {
  chemin: string;
  nombres: (string | number)[];
}

/** Limite bloquante d'un champ à l'édition (spec 55), comptée en caractères ou en mots. */
export interface LimiteTexte {
  max: number;
  unite: "caracteres" | "mots";
}

/** Un texte réécrit, tel que `modifier_textes` le reçoit : `titre`, `sections[0].titre`... */
export interface ModificationTexte {
  chemin: string;
  texte: string;
}

/** Un texte d'un support, avec son chemin (spec 14) et sa limite (spec 55). */
export interface TexteSupport extends ModificationTexte {
  limite: LimiteTexte;
}

/** Une automatisation, telle que `ouvrir_projet` la liste (spec 14). */
export interface Automatisation {
  id: string;
  titre: string;
  support: string;
  /** Tables et colonnes attendues : forme non fixée par la spec (dict ou liste). */
  sources?: unknown;
  /** Date ISO du dernier rejeu réussi, null s'il n'y en a pas eu. */
  derniere_execution: string | null;
  /** Vrai si au moins une source attendue a été redéposée depuis la dernière exécution (spec 47). */
  sources_plus_recentes?: boolean;
}

export type ResultatRejeu =
  | { etat: "publie"; fiche: FicheSupport; message?: string }
  | { etat: "forme_changee"; ecarts: string[] }
  | { etat: "requete_en_echec"; analyse: string; message: string }
  | { etat: "textes_a_revoir"; textes: TexteARevoir[] }
  /** Un test bloquant d'une source attendue est en échec (spec 27) : rien n'est publié. */
  | { etat: "qualite_en_echec"; table: string; tests: TestContrat[] };

/** Contenu de `marque.json` : couleurs en `#RRGGBB`. */
export interface Marque {
  name: string;
  isDark: boolean;
  colors: { primary: string; text: string; background: string; accent?: string };
  fonts?: { heading?: string; body?: string };
  logo?: { light?: string };
  /**
   * Palette des séries calculée par l'agent (`marque.palette`, spec 55), si la réponse la porte :
   * elle n'est pas écrite dans `marque.json`.
   */
  series?: string[];
}

/** Réponse des dépôts de marque : la marque enregistrée et les avertissements du dépôt. */
export interface ResultatMarque {
  marque: Marque;
  avertissements: string[];
}

export type RoleColonne = "mesure" | "dimension" | "date" | "identifiant" | "autre";
export type Agregation = "somme" | "moyenne" | "aucune";

/** Une colonne du contrat (`<table>.contrat.json`), tenu par l'utilisateur. */
export interface ColonneContrat {
  nom: string;
  libelle: string;
  description: string;
  role: RoleColonne;
  unite: string;
  agregation: Agregation;
  sensible: boolean;
  /** Mesures seulement (spec 25). */
  additivite?: Additivite;
  /** Mesures `semi_additive` seulement : la colonne sur laquelle elle ne se somme pas. */
  non_additive_sur?: string;
  /** Qui a décidé chaque champ ; tout ce qui n'est pas `utilisateur` est à confirmer. */
  origines?: Record<string, string>;
}

export type Additivite = "additive" | "semi_additive" | "non_additive";

export type TypeTestQualite =
  "non_nul" | "unique" | "plage" | "valeurs_admises" | "lignes_min" | "fraicheur" | "reference";

/** Un test de qualité déclaré dans le contrat (spec 27). `id` est donné par le code. */
export interface TestContrat {
  id?: number;
  type: TypeTestQualite;
  severite: "bloquant" | "avertissement";
  colonne?: string;
  colonnes?: string[];
  min?: number | string;
  max?: number | string;
  valeurs?: string[];
  minimum?: number;
  jours?: number;
  relation?: { de: string; vers: string };
}

/** Résultat d'un test au dernier contrôle (spec 27). */
export interface ResultatTestQualite {
  id: number;
  etat: "ok" | "echec" | "erreur";
  constate: string;
}

/** `sources/<table>.qualite.json`, tel que `ouvrir().qualite` le rend. */
export interface ControleQualite {
  controle_le: string;
  empreinte: string;
  resultats: ResultatTestQualite[];
}

export interface ConstatDerive {
  type: string;
  colonne: string | null;
  avant: unknown;
  apres: unknown;
  detail: string;
}

/** Ce qu'un dépôt a constaté : dérive depuis le dépôt précédent, puis tests (spec 27). */
export interface CompteRenduQualite {
  derive:
    | { etat: "faite"; constats: ConstatDerive[] }
    | { etat: "non_faite" }
    | { etat: "erreur"; constats?: ConstatDerive[] };
  qualite:
    | {
        etat: "faite";
        resultats: ResultatTestQualite[];
        retires: { id: number; type: string; raison: string }[];
      }
    | { etat: "non_faite" }
    | { etat: "erreur" };
  /** Relance des requêtes certifiées au dépôt (spec 30). Absent avant la spec. */
  requetes?: {
    etat: "faite" | "non_faite" | "erreur";
    relancees?: ResultatRelanceRequete[];
  };
}

/** Une entrée du journal des dépôts, la plus récente d'abord. */
export interface EntreeDepot {
  depose_le: string;
  empreinte: string;
  lignes: number;
  derive: ConstatDerive[];
}

/** Le sens d'une source. La polarité reste dans le profil, pas ici. */
export interface Contrat {
  table: string;
  /** Colonnes (3 au plus, ordre conservé) dont la combinaison est unique ; vide sans clé. */
  cle?: string[];
  origine_cle?: string;
  titre: string;
  description: string;
  grain: string;
  proprietaire: string;
  origine: string;
  fraicheur: string;
  /** Noms retirés au dernier dépôt, liste vide sinon. */
  colonnes_retirees: string[];
  /** Tests de qualité (spec 27). Absent tant que l'agent ne les rend pas : liste vide. */
  tests?: TestContrat[];
  colonnes: ColonneContrat[];
}

export interface ContratOuvert {
  contrat: Contrat;
  /** Part des colonnes avec libellé et description, de 0 à 1. */
  completude: number;
}

export interface TermeGlossaire {
  terme: string;
  definition: string;
  synonymes: string[];
  formule: string;
  /** `table.colonne`. */
  colonnes: string[];
  /** Identifiant de la métrique liée (spec 26), s'il y en a une. */
  metrique?: string;
}

/** Une métrique nommée (spec 26). `etat`, `raison` et `additivite` sont calculés par le code. */
export interface Metrique {
  id: string;
  libelle: string;
  description: string;
  table: string;
  expression: string;
  /** Vide sans filtre. */
  filtre: string;
  unite: string;
  polarite: Polarite;
  synonymes: string[];
  etat?: "valide" | "cassee";
  /** Vide si la métrique est valide. */
  raison?: string;
  additivite?: Additivite;
  /** Colonne sur laquelle une métrique `semi_additive` ne se somme pas, `""` sinon (calculée). */
  non_additive_sur?: string;
}

/** Résultat de « Tester » : `valeur` est `null` quand l'agrégat est NULL. */
export interface ResultatTest {
  id: string;
  valeur: number | null;
}

export type StatutRelation = "proposee" | "confirmee" | "ecartee";

export interface Relation {
  /** `table.colonne`. */
  de: string;
  vers: string;
  cardinalite: "n-1" | "1-1";
  statut: StatutRelation;
}

/** Un événement du journal (spec 16). `debut` et `fin` : `AAAA-MM-JJ` ou `AAAA-MM`. */
export interface Evenement {
  /** Entier donné par le code ; absent d'un événement pas encore enregistré. */
  id?: number;
  debut: string;
  fin: string | null;
  titre: string;
  description: string;
  /** Noms libres ou `table.colonne`. */
  mesures: string[];
}

export interface LigneRefusee {
  /** Numéro de ligne du fichier, en-tête comptée. */
  ligne: number;
  raison: string;
}

/** Compte rendu d'un import CSV : lignes ajoutées au journal, lignes refusées. */
export interface CompteRenduImport {
  ajoutees: number;
  refusees: LigneRefusee[];
}

export type StatutDocument = "draft" | "stable" | "deprecated";

/** Un document de la base de connaissances, tel que `ouvrir_projet` le liste (spec 17). */
export interface DocumentFiche {
  id: string;
  type: string;
  titre: string;
  description: string;
  etiquettes: string[];
  tables: string[];
  statut: StatutDocument;
  perime: boolean;
  /** Titres des diapositives d'un ancien support, sinon vide ou absent. */
  plan?: string[] | null;
  taille_texte: number;
  /** Date `AAAA-MM-JJ`, ou `null` (spec 17). */
  stale_after?: string | null;
}

/** En-tête modifiable d'un document (clés OKF, spec 17). */
export interface EnteteDocument {
  title: string;
  description: string;
  tags: string[];
  tables: string[];
  status: StatutDocument;
  stale_after?: string | null;
}

export interface ProjetOuvert extends FicheProjet {
  sources: Profil[];
  /** Contrat de chaque source, par nom de table. */
  contrats: Record<string, ContratOuvert>;
  termes: TermeGlossaire[];
  relations: Relation[];
  /** Notes libres du glossaire. */
  glossaire: string;
  /** Mémoire du projet : texte, vide si aucune note. */
  memoire: string;
  marque: Marque | null;
  supports: FicheSupport[];
  /** Tableaux de bord (spec 112). Absent tant que l'agent ne les rend pas : liste vide. */
  tableaux_de_bord?: FicheTableau[];
  automatisations: Automatisation[];
  /** Journal d'événements (spec 16). Absent tant que l'agent ne le rend pas : liste vide. */
  evenements?: Evenement[];
  /** Métriques nommées (spec 26). Absent tant que l'agent ne les rend pas : liste vide. */
  metriques?: Metrique[];
  /** Dernier contrôle de qualité par table (spec 27). Absent tant que l'agent ne le rend pas. */
  qualite?: Record<string, ControleQualite>;
  /** Base de connaissances (spec 17). Absent tant que l'agent ne la rend pas : liste vide. */
  documents?: DocumentFiche[];
  /** Requêtes certifiées (spec 30). Absent tant que l'agent ne les rend pas : liste vide. */
  certifiees?: RequeteCertifiee[];
  /** Calendrier du projet (spec 50) ; absent : `{ 1, "lundi" }`. */
  calendrier?: Calendrier;
  /** Sources liées à un fichier du poste (spec 90). */
  liens?: LiensSources;
  /** Ajouts de l'agent annulés (spec 92) : ids d'appel, par fil. */
  annules?: Record<string, string[]>;
}

interface Sortie<T> {
  ok: boolean;
  erreur: string | null;
  resultat: T;
}

/** Ce que le front utilise du client du SDK : permet de le simuler dans les tests. */
export interface ClientProjet {
  runs: {
    wait(threadId: null, assistantId: string, payload?: { input?: unknown }): Promise<unknown>;
  };
}

export class ErreurProjet extends Error {
  /** Vrai quand le serveur n'a pas répondu (réseau), faux quand il a refusé l'action. */
  readonly injoignable: boolean;
  constructor(message: string, injoignable = false) {
    super(message);
    this.name = "ErreurProjet";
    this.injoignable = injoignable;
  }
}

let client: ClientProjet | undefined;

export function definirClient(autre: ClientProjet | undefined) {
  client = autre;
}

/** Le projet nommé par une demande, `null` si elle vaut pour tous (réglages, modèles, liste). */
function projetDe(demande: unknown): string | null {
  const projet = (demande as { projet?: unknown } | null | undefined)?.projet;
  return typeof projet === "string" ? projet : null;
}

/**
 * Spec 112 : un travail à la fois par clé. Pendant qu'il court, seul le dernier demandé attend ; celui
 * qu'il remplace est refusé sans être parti.
 */
function creerDernierSeul() {
  // Présente : un travail court, `null` si aucun autre n'attend.
  const suivants = new Map<string, { lancer: () => void; refuser: () => void } | null>();
  return <T>(cle: string, travail: () => Promise<T>) =>
    new Promise<T>((rendre, refuser) => {
      const lancer = () => {
        suivants.set(cle, null);
        void travail()
          .then(rendre, refuser)
          .finally(() => {
            const suivant = suivants.get(cle);
            if (suivant) suivant.lancer();
            else suivants.delete(cle);
          });
      };
      if (!suivants.has(cle)) {
        lancer();
        return;
      }
      suivants.get(cle)?.refuser();
      suivants.set(cle, {
        lancer,
        refuser: () => refuser(new ErreurProjet("Lecture remplacée par une plus récente.")),
      });
    });
}

/**
 * Le client du SDK, sauf pour les lectures du projet, servies hors de la file (spec 96), et les
 * gestes de rangement (spec 104). Une lecture attend les écritures déjà lancées qui peuvent la
 * concerner : celles du même projet, ou sans projet d'un côté ou de l'autre. Un tour de l'agent peut en
 * retenir une des minutes : ouvrir un autre projet ne l'attend pas. Jamais de délai : un écran qui
 * relirait trop tôt enregistrerait ensuite une liste où l'écriture en attente manque.
 */
function clientParDefaut(): ClientProjet {
  const sdk = new Client({ apiUrl: AGENT_URL });
  const enCours = new Map<Promise<unknown>, string | null>();
  // Spec 98 : deux demandes identiques au même instant (React monte deux fois chaque écran en
  // développement) n'en font qu'une. Jamais au-delà : l'agent a pu écrire entre-temps.
  const lectures = new Map<string, Promise<unknown>>();
  // La place d'un tableau ne vaut que pour la route : refusée, la lecture attend dans la file sans
  // retenir le choix suivant.
  const dernierSeul = creerDernierSeul();
  const lire = (demande: unknown): Promise<unknown> => {
    const cle = JSON.stringify(demande);
    const partagee = lectures.get(cle);
    if (partagee) return partagee;
    const avant = ecrituresAvant(projetDe(demande));
    const partir = () => avant.then(() => lireHorsDeLaFile(demande));
    const tableau = tableauLu(demande);
    const lecture = tableau === null ? partir() : dernierSeul(tableau, partir);
    lectures.set(cle, lecture);
    queueMicrotask(() => lectures.delete(cle));
    return lecture;
  };
  const ecrituresAvant = (lu: string | null) =>
    Promise.allSettled(
      [...enCours]
        .filter(([, ecrit]) => lu === null || ecrit === null || ecrit === lu)
        .map(([ecriture]) => ecriture),
    );
  const suivre = async (ecriture: Promise<unknown>, demande: unknown) => {
    lectures.clear();
    enCours.set(ecriture, projetDe(demande));
    try {
      return await ecriture;
    } finally {
      enCours.delete(ecriture);
    }
  };
  return {
    runs: {
      async wait(fil, assistant, payload) {
        if (assistant === PROJET_ASSISTANT_ID && estLecture(payload?.input)) {
          const lecture = await lire(payload?.input);
          // Repassée par la file, elle n'est pas une écriture : les lectures suivantes ne l'attendent
          // pas. Celle qui lirait le fichier qu'elle y complète est refusée aussi, et la suit.
          return lecture ?? sdk.runs.wait(fil, assistant, payload as { input?: never });
        }
        if (assistant === PROJET_ASSISTANT_ID && estGeste(payload?.input)) {
          const geste = await suivre(ecrireHorsDeLaFile(payload?.input), payload?.input);
          if (geste) return geste;
        }
        const run = sdk.runs.wait(fil, assistant, payload as { input?: never });
        return neRetientPasLesLectures(payload?.input) ? run : suivre(run, payload?.input);
      },
    },
  };
}

function obtenirClient(): ClientProjet {
  client ??= clientParDefaut();
  return client;
}

async function appeler<T>(action: string, args: Record<string, unknown> = {}): Promise<T> {
  let sortie: unknown;
  try {
    sortie = await obtenirClient().runs.wait(null, PROJET_ASSISTANT_ID, {
      input: { action, ...args },
    });
  } catch (e) {
    if (e instanceof ErreurProjet) throw e;
    throw new ErreurProjet(
      "Le serveur de l'agent ne répond pas. Vérifie qu'il tourne sur " + AGENT_URL + ".",
      true,
    );
  }
  const reponse = sortie as Partial<Sortie<T>> | null;
  if (!reponse || typeof reponse.ok !== "boolean") {
    throw new ErreurProjet("Réponse inattendue du serveur de l'agent.");
  }
  if (!reponse.ok) throw new ErreurProjet(reponse.erreur || "Action refusée.");
  return reponse.resultat as T;
}

/** Un fichier déposé, tel que le graphe `projet` le lit (`nom_fichier`, `contenu_b64`). */
export interface FichierDepose {
  nom_fichier: string;
  contenu_b64: string;
}

// --- Spec 19 : marque à partir de liens (graphe `projet`, sans modèle) ---

export interface CouleurCandidate {
  /** `#RRGGBB` majuscules. */
  valeur: string;
  apparitions: number;
  /** Noms des variables CSS qui portent cette couleur. */
  variables: string[];
}

export interface PoliceCandidate {
  nom: string;
  selecteurs: string[];
}

/** Réponse de `extraire` (spec 19), reprise telle quelle par l'assistant `marque` (spec 20). */
export interface CandidatsMarque {
  /** Nom de la variable CSS vers sa couleur. */
  variables: Record<string, string>;
  couleurs: CouleurCandidate[];
  polices: PoliceCandidate[];
  theme_color?: string | null;
  /** Adresses de logos candidats, jamais lues. */
  logos: string[];
  liens_non_lus: string[];
  /** Titre de la première page, 60 caractères au plus. */
  nom?: string;
}

/** Les six rôles d'une marque ; un rôle vide reste à choisir. */
export interface RolesMarque {
  primaire: string | null;
  fond: string | null;
  texte: string | null;
  accent: string | null;
  titres: string | null;
  corps: string | null;
}

export interface PropositionMarque extends RolesMarque {
  /** Texte sur fond (WCAG, deux décimales) ; absent ou null si texte ou fond manque. */
  contraste?: number | null;
  /** Texte d'avertissement quand le contraste est sous 4,5. */
  avertissement?: string | null;
}

export interface ErreurLien {
  adresse: string;
  raison: string;
}

export interface ResultatExtraction {
  candidats: CandidatsMarque;
  proposition: PropositionMarque;
  liens_non_lus: string[];
  erreurs: ErreurLien[];
}

/** Lit les adresses données et les fichiers déposés ; n'écrit rien dans le projet. */
export async function extraireMarque(
  projet: string,
  adresses: string[],
  fichiers: File[],
): Promise<ResultatExtraction> {
  const deposes: FichierDepose[] = await Promise.all(
    fichiers.map(async (f) => ({ nom_fichier: f.name, contenu_b64: await enBase64(f) })),
  );
  return appeler("extraire_marque", { projet, adresses, fichiers: deposes });
}

/** Écrit un `DESIGN.md` minimal et le passe à `definir_marque` (brand check). */
export function composerMarque(
  projet: string,
  roles: RolesMarque,
  nom: string,
  adresses: string[],
): Promise<ResultatMarque> {
  return appeler("composer_marque", { projet, roles, nom, adresses });
}

/**
 * Logo candidat lu depuis son adresse : `definir_logo_depuis_adresse` (`projet`, `adresse`)
 * rend comme `definir_logo` la marque et les avertissements (spec 19).
 */
export function definirLogoDepuisAdresse(projet: string, adresse: string): Promise<ResultatMarque> {
  return appeler("definir_logo_depuis_adresse", { projet, adresse });
}

// --- Spec 92 : annuler un ajout de l'agent (graphe `projet`) ---

export function retirerEnregistrement(
  projet: string,
  objet: string,
  cle: string,
  empreinte: string,
): Promise<{ etat: "retire" | "deja_retire" | "modifie" }> {
  return appeler("retirer_enregistrement", { projet, objet, cle, empreinte });
}

// --- Spec 20 : agents de l'utilisateur (graphe `projet`) ---

export type OutilAgent = "interroger" | "composer_support" | "memoriser" | "enregistrer";
export type PorteeAgent = "global" | "projet";

export interface AgentUtilisateur {
  nom: string;
  description: string;
  skill: string;
  outils: OutilAgent[];
  modele?: string | null;
  /** Spec 61 : niveau de réflexion fixé par l'agent ; absent ou null : il ne fixe rien. */
  raisonnement?: string | null;
  /** Portée de l'agent, à passer à `supprimer_agent` ; absente, on la tient pour `projet`. */
  portee?: PorteeAgent;
}

export function listerAgents(projet: string): Promise<AgentUtilisateur[]> {
  return appeler("lister_agents", { projet });
}

/** Noms de `config.MODELES_PERMIS` (spec 20, action `modeles_permis`, sans argument). */
export function lireModelesPermis(): Promise<string[]> {
  return appeler("modeles_permis");
}

export function definirAgent(
  projet: string,
  portee: PorteeAgent,
  agent: Omit<AgentUtilisateur, "portee">,
  /** Vrai : un nom déjà pris dans cette portée est refusé, au lieu d'être remplacé. */
  creation = false,
): Promise<unknown> {
  const { modele, raisonnement, ...reste } = agent;
  return appeler("definir_agent", {
    projet,
    portee,
    ...reste,
    ...(modele ? { modele } : {}),
    ...(raisonnement ? { raisonnement } : {}),
    ...(creation ? { creation } : {}),
  });
}

export function supprimerAgent(projet: string, portee: PorteeAgent, nom: string): Promise<null> {
  return appeler("supprimer_agent", { projet, portee, nom });
}

// --- Spec 20 : assistants intégrés (graphe `assistant`, un modèle, aucune écriture) ---

export type NomAssistant = "documenter" | "marque" | "relire";

/** Sortie du graphe `assistant`, sans l'enveloppe `ok` du graphe `projet`. */
export interface SortieAssistant<P> {
  etat: "propose" | "illisible" | "refuse";
  proposition: P | null;
  /** Textes : ce que le code a écarté, ou la raison d'un refus. */
  rejets: string[];
}

/** Proposition de `documenter` ; voir `features/parametres/relecture.ts`. */
export interface PropositionDocumenter {
  titre?: string;
  description?: string;
  grain?: string;
  colonnes?: { nom: string; libelle?: string; description?: string; unite?: string }[];
}

/** Proposition de `marque` : les rôles et le contraste calculé par le code. */
export type PropositionAssistantMarque = PropositionMarque;

/**
 * Appelle l'assistant. `cible` : le nom de la table pour `documenter`, les candidats d'une
 * extraction pour `marque`. Une exécution qui échoue (clé de modèle absente, par exemple) dit
 * quelle clé manque quand `reglages` la voit absente ; les boutons de l'interface restent.
 */
export async function lancerAssistant<P>(
  assistant: NomAssistant,
  projet: string,
  cible: unknown,
): Promise<SortieAssistant<P>> {
  let sortie: unknown;
  try {
    sortie = await obtenirClient().runs.wait(null, ASSISTANT_ASSISTANT_ID, {
      input: { assistant, projet, cible },
    });
  } catch (e) {
    let cles: CleHarnais[];
    try {
      cles = (await lireReglages()).cles;
    } catch {
      throw new ErreurProjet(
        "Le serveur de l'agent ne répond pas. Vérifie qu'il tourne sur " + AGENT_URL + ".",
      );
    }
    throw new ErreurProjet(messageEchecAssistant(cles, e));
  }
  const reponse = sortie as Partial<SortieAssistant<P>> | null;
  if (!reponse || typeof reponse.etat !== "string") {
    throw new ErreurProjet("Réponse inattendue de l'assistant.");
  }
  return {
    etat: reponse.etat,
    proposition: reponse.proposition ?? null,
    rejets: reponse.rejets ?? [],
  };
}

/** Contenu d'un fichier en base64, lu par morceaux pour ne pas saturer la pile. */
export async function enBase64(fichier: File): Promise<string> {
  const octets = new Uint8Array(await fichier.arrayBuffer());
  let binaire = "";
  const morceau = 0x8000;
  for (let i = 0; i < octets.length; i += morceau) {
    binaire += String.fromCharCode(...octets.subarray(i, i + morceau));
  }
  return btoa(binaire);
}

export type SourceReglage = "environnement" | "utilisateur" | "defaut";
export type TypeReglage = "liste" | "entier" | "nombre" | "texte";

/** Un réglage exposé du harnais (liste blanche côté agent), modifiable depuis la spec 62. */
export interface Reglage {
  nom: string;
  libelle: string;
  valeur: string | number;
  defaut: string | number;
  surcharge?: boolean;
  /** `CONSTAT_<NOM>` quand le réglage est surchargé, sinon `null`. */
  variable?: string | null;
  /** D'où vient la valeur en usage (spec 62). */
  source: SourceReglage;
  type: TypeReglage;
  /** Bornes d'un nombre, longueur d'un texte ; `null` pour une liste. */
  min: number | null;
  max: number | null;
  /** Valeurs permises d'une liste (`""` : « Auto » pour la réflexion), `null` sinon. */
  choix: string[] | null;
}

/** Un réglage du fichier de l'utilisateur ignoré au démarrage (spec 62). */
export interface ReglageIgnore {
  nom: string;
  raison: string;
}

/** Une clé attendue : sa présence seulement, jamais sa valeur. */
export interface CleHarnais {
  nom: string;
  role: string;
  presente: boolean;
  /** D'où vient la clé en usage (spec 59). */
  source?: "trousseau" | "environnement" | null;
  /** Quatre derniers caractères de la clé en usage, sans « … » (spec 59). */
  fin?: string | null;
}

/** Spec 108 : où partent les traces, et ce que LangSmith a répondu aux derniers envois. */
export interface EtatLangsmith {
  /** `null` : une adresse hors de la liste, posée dans l'environnement. */
  region: string | null;
  source: "environnement" | "utilisateur" | "defaut";
  /** `null` : pas encore de réponse pour cette clé et cette région. */
  reponse: "acceptee" | "refusee" | "injoignable" | null;
  regions: { id: string; nom: string; site: string }[];
}

export interface ReglagesHarnais {
  /** Absent d'un agent d'avant la spec 108. */
  langsmith?: EtatLangsmith;
  reglages: Reglage[];
  /** Ce que `reglages.json` a laissé de côté au démarrage (spec 62). */
  ignores?: ReglageIgnore[];
  cles: CleHarnais[];
  /** Faux quand le trousseau du système n'est pas utilisable sur ce poste (spec 59). */
  trousseau_disponible?: boolean;
  versions: Record<string, string>;
}

export function lireReglages(): Promise<ReglagesHarnais> {
  return appeler("reglages");
}

/** Ce que rendent `definir_reglages` et `retablir_reglage` : les réglages relus. */
export interface ResultatReglages {
  reglages: Reglage[];
  ignores?: ReglageIgnore[];
}

/** Spec 62 : enregistre les valeurs données (typées : un entier est un nombre JSON). Tout ou rien. */
export function definirReglages(
  valeurs: Record<string, string | number>,
): Promise<ResultatReglages> {
  return appeler("definir_reglages", { valeurs });
}

/** Spec 62 : retire la valeur de l'utilisateur, le défaut de `config.py` revient. */
export function retablirReglage(nom: string): Promise<ResultatReglages> {
  return appeler("retablir_reglage", { nom });
}

/** `inclureArchives` : toutes les fiches, archivées comprises (filtre « Archivés », spec 46). */
export function listerProjets({
  inclureArchives = false,
}: { inclureArchives?: boolean } = {}): Promise<FicheProjet[]> {
  return appeler("lister", inclureArchives ? { inclure_archives: true } : {});
}

/** Spec 46 : renomme le projet (1 à 80 caractères) ; l'identifiant et le dossier ne changent pas. */
export function renommerProjet(projet: string, nom: string): Promise<FicheProjet> {
  return appeler("renommer_projet", { projet, nom });
}

/** Spec 46 : épingle, archive ou ordre (décision 0020) ; une clé absente laisse la valeur. */
export function definirEtatProjet(projet: string, etat: EtatLigne): Promise<FicheProjet> {
  return appeler("definir_etat_projet", { projet, ...etat });
}

/** Spec 70 : épingle, archive, titre affiché ou ordre d'un support ; une clé absente laisse la valeur. */
export function definirEtatSupport(
  projet: string,
  support: string,
  etat: EtatLigne & { titre?: string },
): Promise<unknown> {
  return appeler("etat_support", { projet, support, ...etat });
}

/** Spec 70 : épingle ou ordre d'une source (l'archive viendra avec la spec 71). */
export function definirEtatSource(
  projet: string,
  table: string,
  etat: EtatLigne,
): Promise<unknown> {
  return appeler("etat_source", { projet, table, ...etat });
}

/** Spec 70 : le dossier du support, toutes versions comprises, part dans la corbeille. */
export function supprimerSupport(projet: string, support: string): Promise<null> {
  return appeler("supprimer_support", { projet, support });
}

/**
 * Spec 46 : `confirmation` est le nom exact du projet. Le serveur déplace le dossier dans la
 * corbeille des données, rien n'est effacé. Il ne touche pas aux fils de conversation.
 */
export function supprimerProjet(projet: string, confirmation: string): Promise<null> {
  return appeler("supprimer_projet", { projet, confirmation });
}

export type NatureSuggestion = "certifiee" | "metrique" | "gabarit" | "skill";

/** Une question de départ (spec 44), fabriquée par le code sans modèle. */
export interface Suggestion {
  texte: string;
  nature: NatureSuggestion;
}

/** Spec 44 : jusqu'à 5 questions de départ, `[]` pour un projet sans source. */
export function suggererQuestions(projet: string): Promise<Suggestion[]> {
  return appeler("suggerer", { projet });
}

export function creerProjet(nom: string): Promise<FicheProjet> {
  return appeler("creer", { nom });
}

/** Diagnostic du poste (spec 45), sans projet ni modèle : la liste des contrôles. */
export function diagnostiquer(): Promise<Controle[]> {
  return appeler("diagnostiquer");
}

/** Texte du diagnostic prêt à coller dans un rapport (sans chemin ni clé, fabriqué par l'agent). */
export async function texteDiagnostic(): Promise<string> {
  const texte = await appeler<string>("texte_diagnostic");
  if (typeof texte !== "string" || !texte.trim()) {
    throw new ErreurProjet("L'agent n'a pas fourni le texte du diagnostic.");
  }
  return texte;
}

/** Crée le projet d'exemple « Exemple : ventes » (spec 45). */
export function creerExemple(): Promise<FicheProjet> {
  return appeler("creer_exemple");
}

/** Spec 84, décision 0025 : progression lue hors de la file des runs (un run attendrait la fin). */
async function lireProgressionExempleRiche(): Promise<string | null> {
  const reponse = await fetch(`${AGENT_URL}/constat/exemple-riche/progression`);
  if (!reponse.ok) return null;
  const corps = (await reponse.json()) as { texte?: unknown } | null;
  return typeof corps?.texte === "string" && corps.texte ? corps.texte : null;
}

/** Une création de l'exemple riche à la fois par onglet : accueil et palette partagent ce verrou. */
let exempleRicheEnCours = false;

/**
 * Crée le projet d'exemple riche « Exemple : Orvane » (spec 84). Tant que la création tourne,
 * lit la progression toutes les 800 ms environ ; une réponse vide ou une erreur est ignorée, un
 * texte inchangé n'est pas rendu deux fois, une réponse arrivée après la fin non plus. Un second
 * appel pendant une création est refusé sans lancer de run (sinon « Exemple : Orvane 2 »).
 */
export async function creerExempleRiche(
  surProgression?: (texte: string) => void,
): Promise<FicheProjet> {
  if (exempleRicheEnCours) {
    throw new ErreurProjet("L'exemple riche est déjà en cours de création.");
  }
  exempleRicheEnCours = true;
  let fini = false;
  let dernier: string | null = null;
  let minuterie: ReturnType<typeof setInterval> | undefined;
  if (surProgression) {
    minuterie = setInterval(() => {
      void lireProgressionExempleRiche()
        .then((texte) => {
          if (fini || !texte || texte === dernier) return;
          dernier = texte;
          surProgression(texte);
        })
        .catch(() => undefined);
    }, 800);
  }
  try {
    return await appeler<FicheProjet>("creer_exemple_riche");
  } finally {
    fini = true;
    exempleRicheEnCours = false;
    if (minuterie !== undefined) clearInterval(minuterie);
  }
}

/**
 * Crée un projet au nom du fichier et y dépose la source, en une action (spec 45). Si le dépôt est
 * refusé, aucun projet ne reste. Classeur à plusieurs feuilles : projet sans source, `source`
 * vaut `feuille_a_choisir`.
 */
export async function creerDepuisFichier(
  fichier: File,
): Promise<{ projet: FicheProjet; source: ResultatSource }> {
  return appeler("creer_depuis_fichier", {
    nom_fichier: fichier.name,
    contenu_b64: await enBase64(fichier),
  });
}

export function ouvrirProjet(projet: string): Promise<ProjetOuvert> {
  return appeler("ouvrir", { projet });
}

/**
 * Dépose un fichier. Pour un classeur à plusieurs feuilles sans `feuille`, l'agent rend
 * `feuille_a_choisir` et n'écrit rien (spec 21).
 */
export async function ajouterSource(
  projet: string,
  fichier: File,
  feuille?: string,
): Promise<ResultatSource> {
  return appeler("ajouter_source", {
    projet,
    nom_fichier: fichier.name,
    contenu_b64: await enBase64(fichier),
    ...(feuille === undefined ? {} : { feuille }),
  });
}

/** Ce que le dépôt d'un fichier a donné (spec 22). */
export interface CompteRenduDepot {
  fichier: string;
  ajoute: boolean;
  /** « ajouté », ou la raison du refus. */
  message: string;
  /** Dépôt fait en liant un fichier du poste (spec 90) : ne vaut que tant que le lien existe. */
  lie?: boolean;
  /** Source ajoutée : sa table et ce que le dépôt a constaté (spec 27). */
  table?: string;
  compteRendu?: CompteRenduQualite;
  /** Classeur à plusieurs feuilles : rien n'est ajouté tant que les feuilles ne sont pas choisies. */
  feuilles?: FeuilleClasseur[];
}

/** Dépôts un par un : un refus n'arrête pas les suivants. Un compte rendu par dépôt, sans lever. */
async function deposerUnParUn(
  projet: string,
  depots: { fichier: File; nom: string; feuille?: string }[],
): Promise<CompteRenduDepot[]> {
  const compteRendu: CompteRenduDepot[] = [];
  for (const { fichier, nom, feuille } of depots) {
    try {
      const resultat = await ajouterSource(projet, fichier, feuille);
      compteRendu.push(
        estFeuilleAChoisir(resultat)
          ? {
              fichier: nom,
              ajoute: false,
              message: "feuilles à choisir",
              feuilles: resultat.feuilles,
            }
          : {
              fichier: nom,
              ajoute: true,
              message: resultat.lien_retire
                ? "ajouté, le lien avec le fichier du poste est retiré"
                : "ajouté",
              ...(resultat.compte_rendu
                ? { table: resultat.table, compteRendu: resultat.compte_rendu }
                : {}),
            },
      );
    } catch (e) {
      compteRendu.push({
        fichier: nom,
        ajoute: false,
        message: e instanceof Error ? e.message : "Fichier refusé.",
      });
    }
  }
  return compteRendu;
}

/** Spec 90 : lie une source au fichier de ce chemin, et la dépose. */
export function lierSource(projet: string, chemin: string): Promise<Profil> {
  return appeler("lier_source", { projet, chemin_fichier: chemin });
}

/** Spec 90 : la source reste, elle ne suit plus son fichier. */
export function delierSource(projet: string, table: string): Promise<null> {
  return appeler("delier_source", { projet, table });
}

/** Spec 90 : redépose les sources liées dont le fichier a changé ; un résultat par source liée. */
export function actualiserSources(projet: string): Promise<SourceVerifiee[]> {
  return appeler("actualiser_sources", { projet });
}

/** Dépose les fichiers ; rend un compte rendu par fichier, dans l'ordre. */
export function deposerSources(projet: string, fichiers: File[]): Promise<CompteRenduDepot[]> {
  return deposerUnParUn(
    projet,
    fichiers.map((fichier) => ({ fichier, nom: fichier.name })),
  );
}

/** Importe les feuilles choisies d'un classeur ; rend un compte rendu par feuille. */
export function deposerFeuilles(
  projet: string,
  fichier: File,
  feuilles: string[],
): Promise<CompteRenduDepot[]> {
  return deposerUnParUn(
    projet,
    feuilles.map((feuille) => ({ fichier, nom: `${fichier.name}, feuille ${feuille}`, feuille })),
  );
}

/** Sans projet : skills intégrés et globaux, tous actifs. */
export function listerSkills(projet: string | null): Promise<Skill[]> {
  return appeler("lister_skills", projet ? { projet } : {});
}

/**
 * Consignes d'un skill : action `lire_skill` (`projet`, `nom`) de la spec 18, qui rend la fiche
 * du skill, dont `consignes`.
 */
export async function lireSkill(projet: string | null, nom: string): Promise<string> {
  const { consignes } = await appeler<{ consignes?: string }>("lire_skill", {
    ...(projet ? { projet } : {}),
    nom,
  });
  return consignes ?? "";
}

export function definirSkill(
  projet: string | null,
  portee: PorteeSkill,
  nom: string,
  description: string,
  consignes: string,
  /** Vrai : un nom déjà pris dans cette portée est refusé, au lieu d'être remplacé. */
  creation = false,
): Promise<unknown> {
  return appeler("definir_skill", {
    ...(projet ? { projet } : {}),
    portee,
    nom,
    description,
    consignes,
    ...(creation ? { creation } : {}),
  });
}

export function supprimerSkill(
  projet: string | null,
  portee: PorteeSkill,
  nom: string,
): Promise<null> {
  return appeler("supprimer_skill", { ...(projet ? { projet } : {}), portee, nom });
}

export function activerSkill(projet: string, nom: string, actif: boolean): Promise<unknown> {
  return appeler("activer_skill", { projet, nom, actif });
}

export function supprimerSource(projet: string, table: string): Promise<null> {
  return appeler("supprimer_source", { projet, table });
}

export function definirGlossaire(projet: string, texte: string): Promise<null> {
  return appeler("definir_glossaire", { projet, texte });
}

export function definirPolarite(
  projet: string,
  table: string,
  colonne: string,
  polarite: Polarite,
): Promise<null> {
  return appeler("definir_polarite", { projet, table, colonne, polarite });
}

/** `origine: "import"` marque les champs qui changent comme venus d'un import (spec 53). */
export function definirContrat(
  projet: string,
  table: string,
  contrat: Contrat,
  origine?: "import",
): Promise<null> {
  return appeler(
    "definir_contrat",
    origine ? { projet, table, contrat, origine } : { projet, table, contrat },
  );
}

// --- Spec 53 : interopérabilité (graphe `projet`, sans modèle) ---

/** Proposition d'un contrat importé : voir `features/parametres/relectureImport.ts`. */
export type PropositionImportContrat = PropositionImport;

/** Lit un fichier ODCS ou dbt et rend une proposition, sans rien écrire. */
export function importerContrat(
  projet: string,
  table: string,
  nomFichier: string,
  contenuB64: string,
): Promise<PropositionImportContrat> {
  return appeler("importer_contrat", {
    projet,
    table,
    nom_fichier: nomFichier,
    contenu_b64: contenuB64,
  });
}

/** Archive ZIP (bundle OKF) du projet, sans les données, en base64. */
export interface ExportProjet {
  nom_fichier: string;
  contenu_b64: string;
  fiches: number;
}

export function exporterProjet(projet: string): Promise<ExportProjet> {
  return appeler("exporter_projet", { projet });
}

/** Tests que le code propose pour une source, sans rien écrire (spec 27). */
export function proposerTests(projet: string, table: string): Promise<TestContrat[]> {
  return appeler("proposer_tests", { projet, table });
}

/** Exécute les tests de la source et rend le contrôle (spec 27). */
export function controlerQualite(projet: string, table: string): Promise<ControleQualite> {
  return appeler("controler_qualite", { projet, table });
}

/** Journal des dépôts d'une source, le plus récent d'abord (spec 27). */
export function lireDepots(projet: string, table: string): Promise<EntreeDepot[]> {
  return appeler("lire_depots", { projet, table });
}

/**
 * Passe à `utilisateur` l'origine des champs des colonnes nommées (toutes si absent) ; la clé est
 * toujours confirmée. Rend le contrat écrit, comme `definir_contrat`.
 */
export function confirmerContrat(
  projet: string,
  table: string,
  colonnes?: string[],
): Promise<ContratOuvert> {
  return appeler("confirmer_contrat", colonnes ? { projet, table, colonnes } : { projet, table });
}

export function definirTermes(projet: string, termes: TermeGlossaire[]): Promise<null> {
  return appeler("definir_termes", { projet, termes });
}

export function definirRelations(projet: string, relations: Relation[]): Promise<null> {
  return appeler("definir_relations", { projet, relations });
}

/** Texte YAML (ODCS v3.2.0) du contrat d'une source. */
export async function exporterContrat(projet: string, table: string): Promise<string> {
  const { yaml } = await appeler<{ yaml: string }>("exporter_contrat", { projet, table });
  return yaml;
}

export function definirMemoire(projet: string, texte: string): Promise<null> {
  return appeler("definir_memoire", { projet, texte });
}

export async function definirMarque(projet: string, fichier: File): Promise<ResultatMarque> {
  return appeler("definir_marque", {
    projet,
    nom_fichier: fichier.name,
    contenu_b64: await enBase64(fichier),
  });
}

export async function definirLogo(projet: string, fichier: File): Promise<ResultatMarque> {
  return appeler("definir_logo", {
    projet,
    nom_fichier: fichier.name,
    contenu_b64: await enBase64(fichier),
  });
}

export function supprimerMarque(projet: string): Promise<null> {
  return appeler("supprimer_marque", { projet });
}

/**
 * Refus de `lire_support` pour une version publiée avant le moteur de rendu (spec 55). Le panneau
 * propose alors la restauration, qui la republie depuis `rejeu.json`.
 */
export const MESSAGE_ANCIEN_MOTEUR =
  "Cette version a été publiée par l'ancien moteur. Restaure-la pour l'ouvrir.";

/** Vrai si l'erreur est le refus d'une version publiée par l'ancien moteur. */
export function estRefusAncienMoteur(erreur: unknown): boolean {
  if (!(erreur instanceof ErreurProjet)) return false;
  // Sur un fragment stable, apostrophes typographiques comprises.
  return erreur.message.replace(/’/g, "'").includes("publiée par l'ancien moteur");
}

/**
 * Support d'une version (spec 55) : sa structure résolue, chaque graphique avec ses données
 * masquées, et la copie du logo de la version en adresse `data:`.
 */
export async function lireSupport(
  projet: string,
  support: string,
  version: number,
): Promise<LectureSupport> {
  const lecture = await appeler<Partial<LectureSupport> | null>("lire_support", {
    projet,
    support,
    version,
  });
  if (!lecture || typeof lecture.support !== "object" || lecture.support === null) {
    throw new ErreurProjet("Réponse inattendue du serveur de l'agent.");
  }
  if (!Array.isArray(lecture.support.diapositives)) {
    throw new ErreurProjet("Réponse inattendue du serveur de l'agent.");
  }
  return { support: lecture.support, logo: typeof lecture.logo === "string" ? lecture.logo : null };
}

/** Spec 109 : une analyse montrée dans la conversation, copie figée masquée par le contrat du moment. */
export interface AffichageLu {
  id: string;
  analyse: string;
  /** Description de l'analyse ; `null` si elle n'en a pas. */
  libelle: string | null;
  /** Ce qui se dessine : `candidates` porte toutes les formes possibles, `tableau` compris. */
  graphique: Graphique;
  polarite: Polarite | null;
  /** Données brutes, pour « Copier en CSV » seulement. */
  colonnes: string[];
  lignes: string[][];
}

async function demanderAffichage(
  action: "lire_affichage" | "forme_affichage",
  champs: Record<string, string>,
): Promise<AffichageLu> {
  const lecture = await appeler<{ affichage?: Partial<AffichageLu> } | null>(action, champs);
  const lu = lecture?.affichage;
  if (
    !lu?.graphique ||
    !Array.isArray(lu.graphique.candidates) ||
    !Array.isArray(lu.colonnes) ||
    !Array.isArray(lu.lignes)
  ) {
    throw new ErreurProjet("Réponse inattendue du serveur de l'agent.");
  }
  return lu as AffichageLu;
}

export function lireAffichage(projet: string, affichage: string): Promise<AffichageLu> {
  return demanderAffichage("lire_affichage", { projet, affichage });
}

/** Enregistre la forme choisie par l'utilisateur et rend l'affichage relu. */
export function choisirFormeAffichage(
  projet: string,
  affichage: string,
  forme: Composition,
): Promise<AffichageLu> {
  return demanderAffichage("forme_affichage", { projet, affichage, forme });
}

// --- Spec 112 : tableaux de bord, recalculés à chaque lecture (décision 0037) ---

/** Un tableau de bord dans la liste du projet ouvert, sans aucune valeur. */
export interface FicheTableau extends EtatLigne {
  tableau: string;
  titre: string;
  version: number;
  modifie_le: string;
}

export interface VersionTableau {
  version: number;
  titre: string;
  cree_le: string;
  origine: "agent" | "retablie" | "grille";
}

export type PeriodeFiltre = "tout" | "dernier_mois" | "3_mois" | "12_mois" | "annee";

/**
 * Ce que l'utilisateur a choisi dans un filtre, tel que l'agent le lit. `{ valeurs: [] }` vaut
 * « tout » ; un filtre absent de la demande garde son départ.
 */
export type ChoixFiltre =
  { valeurs: string[] } | { periode: PeriodeFiltre } | { debut: string; fin: string };

interface FiltreCommun {
  id: string;
  libelle: string;
  /** Faux : le filtre est désactivé, `raison` dit pourquoi. */
  actif: boolean;
  raison: string | null;
}

export interface FiltreValeurs extends FiltreCommun {
  genre: "valeurs";
  options: { valeur: string; lignes: number }[];
  valeurs: string[];
  /** Valeurs choisies qui ne sont plus dans les données. */
  retirees: number;
}

/** Dates `AAAA-MM-JJ`. `periode` : `null` (ou autre) quand les dates sont choisies à la main. */
export interface FiltrePeriode extends FiltreCommun {
  genre: "periode";
  periode: PeriodeFiltre | null;
  debut: string | null;
  fin: string | null;
  bornes: { debut: string; fin: string } | null;
}

export type FiltreLu = FiltreValeurs | FiltrePeriode;

/** Place sur douze colonnes, décidée par l'agent ; `colonne` et `ligne` comptent à partir de 1. */
export interface PlaceVignette {
  colonne: number;
  ligne: number;
  largeur: number;
  hauteur: number;
}

export interface VignetteLue {
  id: string;
  titre: string;
  place: PlaceVignette;
  /** `vide` : aucune ligne ne correspond, ce n'est pas une erreur. */
  etat: "pret" | "vide" | "erreur";
  /** `null` hors de `pret`. */
  graphique: Graphique | null;
  polarite: Polarite | null;
  /** Données filtrées et masquées, pour « Copier en CSV ». */
  colonnes: string[];
  lignes: string[][];
  description: string | null;
  /** `null` : l'agent ne sait pas récrire cette requête sans valeur sensible. */
  sql: string | null;
  mentions: { code: string; texte: string }[];
  /** `demande` : message prêt pour l'agent ; `null` quand il n'y peut rien. */
  erreur: { code: string; texte: string; demande: string | null } | null;
}

export interface TableauLu {
  id: string;
  titre: string;
  version: number;
  /** Date de la plus ancienne des sources lues. */
  donnees_du: string | null;
  alertes: { code: string; texte: string }[];
  onglets: { id: string; titre: string; grille: string }[];
  /** L'onglet calculé : ses vignettes seulement. */
  onglet: string;
  filtres: FiltreLu[];
  vignettes: VignetteLue[];
}

/** Calcule un onglet du tableau avec les filtres choisis. Sans `version` : la version courante. */
export async function lireTableauDeBord(
  projet: string,
  tableau: string,
  choix: {
    onglet?: string | null;
    filtres?: Record<string, ChoixFiltre>;
    version?: number | null;
  } = {},
): Promise<TableauLu> {
  const { onglet, filtres = {}, version } = choix;
  const lecture = await appeler<{ tableau_de_bord?: Partial<TableauLu> } | null>(
    "lire_tableau_de_bord",
    {
      projet,
      tableau,
      ...(onglet ? { onglet } : {}),
      ...(Object.keys(filtres).length > 0 ? { filtres } : {}),
      ...(version ? { version } : {}),
    },
  );
  const lu = lecture?.tableau_de_bord;
  if (
    !lu ||
    !Array.isArray(lu.onglets) ||
    !Array.isArray(lu.filtres) ||
    !Array.isArray(lu.vignettes)
  ) {
    throw new ErreurProjet("Réponse inattendue du serveur de l'agent.");
  }
  return lu as TableauLu;
}

export function listerVersionsTableau(projet: string, tableau: string): Promise<VersionTableau[]> {
  return appeler("versions_tableau_de_bord", { projet, tableau });
}

/** Un geste, hors de la file : épingle, archive, titre ou ordre ; une clé absente laisse la valeur. */
export function definirEtatTableau(
  projet: string,
  tableau: string,
  etat: EtatLigne & { titre?: string },
): Promise<unknown> {
  return appeler("etat_tableau_de_bord", { projet, tableau, ...etat });
}

// Ces trois écritures attendent la file : un tour de l'agent peut modifier le même tableau.

/** Le dossier du tableau, toutes versions comprises, part dans la corbeille. */
export function supprimerTableau(projet: string, tableau: string): Promise<unknown> {
  return appeler("supprimer_tableau_de_bord", { projet, tableau });
}

/** Rend courante une ancienne version, en une version de plus. */
export function retablirTableau(
  projet: string,
  tableau: string,
  version: number,
): Promise<unknown> {
  return appeler("retablir_tableau_de_bord", { projet, tableau, version });
}

/** Change la mise en page d'un onglet, en une version de plus. */
export function changerGrilleTableau(
  projet: string,
  tableau: string,
  onglet: string,
  grille: string,
): Promise<unknown> {
  return appeler("grille_tableau_de_bord", { projet, tableau, onglet, grille });
}

export type RoleVignette = "chiffre" | "evolution" | "comparaison" | "detail";

/** Une mise en page d'onglet : ses places, dans l'ordre, chacune avec son rôle. */
export interface GrilleTableau {
  id: string;
  nom: string;
  places: (PlaceVignette & { role: RoleVignette })[];
}

/** Un tableau de bord prêt à remplir. `raison` : ce qui manque aux données quand il est impossible. */
export interface Trame {
  id: string;
  nom: string;
  famille: string;
  /** À quoi elle sert, en une phrase. */
  pour: string;
  possible: boolean;
  raison: string | null;
  onglets: { titre: string; grille: string; vignettes: { role: RoleVignette; montre: string }[] }[];
  filtres: string[];
}

export interface CatalogueTableaux {
  familles: { id: string; nom: string }[];
  grilles: GrilleTableau[];
  trames: Trame[];
}

/** Le catalogue des trames et des grilles, avec ce que les données du projet permettent. */
export function lireTrames(projet: string): Promise<CatalogueTableaux> {
  return appeler("lire_trames", { projet });
}

/**
 * Textes d'une version, lus dans son `rejeu.json` (spec 15). L'action est refusée pour une
 * version sans `rejeu.json` : le panneau en déduit que la version ne peut être ni modifiée ni
 * automatisée.
 */
export async function lireTextes(
  projet: string,
  support: string,
  version: number,
): Promise<TexteSupport[]> {
  const { textes } = await appeler<{ textes: TexteSupport[] }>("lire_textes", {
    projet,
    support,
    version,
  });
  return textes;
}

/** Publie la version suivante avec les textes réécrits ; rend sa fiche (spec 15). */
export function modifierTextes(
  projet: string,
  support: string,
  version: number,
  modifications: ModificationTexte[],
): Promise<FicheSupport> {
  return appeler("modifier_textes", { projet, support, version, modifications });
}

/**
 * Publie la version suivante avec une autre composition pour un graphique (spec 55), `chemin`
 * étant celui du graphique. `version` est celle qui est affichée : le serveur refuse si ce n'est
 * plus la dernière. Refusée aussi hors des candidates du graphique.
 */
export function changerComposition(
  projet: string,
  support: string,
  version: number,
  chemin: string,
  composition: Composition,
): Promise<FicheSupport> {
  return appeler("changer_composition", { projet, support, version, chemin, composition });
}

// --- Spec 89 : édition de la mise en scène (graphe `projet`, sans modèle) ---

/** Un changement de l'édition en cours ; chaque chemin désigne l'état laissé par les précédents. */
export type Changement =
  | { type: "texte"; chemin: string; texte: string }
  | { type: "gabarit"; chemin: string; gabarit: string }
  | { type: "composition"; chemin: string; composition: string }
  | { type: "mesure"; chemin: string; mesure: string }
  /** `chemin` : celui du graphique ; `modalite: null` enlève la mise en avant. */
  | { type: "mise_en_avant"; chemin: string; modalite: string | null }
  /** `vers` : une diapositive (placée juste avant elle) ou `sections[s]` (fin de section). */
  | { type: "ordre"; chemin: string; vers: string }
  | { type: "supprimer"; chemin: string }
  | { type: "annexe"; chemin: string; valeur: boolean }
  | { type: "cle"; chemin: string; valeur: boolean }
  | { type: "ajouter"; analyse: string; vers?: string };

/** Un choix proposé par le serveur ; `raison` : une phrase, pour un choix impossible. */
export interface OptionGabarit {
  gabarit: string;
  possible: boolean;
  raison?: string;
}

export interface OptionComposition {
  composition: string;
  possible: boolean;
  raison?: string;
}

/** Ce que le moteur juge possible, par chemin (`possibles` d'`apercu_edition`). */
export interface PossiblesEdition {
  diapositives: Record<string, { gabarits: OptionGabarit[] }>;
  graphiques: Record<string, { compositions: OptionComposition[]; mesures: string[] }>;
  analyses: { id: string; description: string }[];
}

/** Réponse d'`apercu_edition` : le support de l'édition en cours, calculé sans rien écrire. */
export interface ApercuEdition extends LectureSupport {
  possibles: PossiblesEdition;
  textes: TexteSupport[];
  textes_non_verifies: TexteNonVerifie[];
}

/** Aperçu de `version` avec les changements de l'édition en cours (spec 89) ; rien n'est écrit. */
export function apercuEdition(
  projet: string,
  support: string,
  version: number,
  changements: readonly Changement[],
): Promise<ApercuEdition> {
  return appeler("apercu_edition", { projet, support, version, changements });
}

/**
 * Publie l'édition en cours en une seule version (spec 89) ; rend sa fiche. Refusée si `version`
 * n'est plus la dernière, si la liste est vide ou si un changement ne prend pas.
 */
export function publierEdition(
  projet: string,
  support: string,
  version: number,
  changements: readonly Changement[],
): Promise<FicheSupport> {
  return appeler("publier_edition", { projet, support, version, changements });
}

export function creerAutomatisation(
  projet: string,
  support: string,
  version: number,
  titre: string,
): Promise<Automatisation> {
  return appeler("creer_automatisation", { projet, support, version, titre });
}

export function supprimerAutomatisation(projet: string, automatisation: string): Promise<null> {
  return appeler("supprimer_automatisation", { projet, automatisation });
}

export function definirEvenements(projet: string, evenements: Evenement[]): Promise<null> {
  return appeler("definir_evenements", { projet, evenements });
}

/** Spec 26 : remplace la liste entière ; un refus nomme la métrique en cause. */
export function definirMetriques(projet: string, metriques: Metrique[]): Promise<Metrique[]> {
  return appeler("definir_metriques", { projet, metriques });
}

/** Spec 26 : valeur calculée par la métrique sur la source entière. */
export function testerMetrique(projet: string, id: string): Promise<ResultatTest> {
  return appeler("tester_metrique", { projet, id });
}

export async function importerEvenements(
  projet: string,
  fichier: File,
): Promise<CompteRenduImport> {
  const compte = await appeler<Partial<CompteRenduImport> | null>("importer_evenements", {
    projet,
    nom_fichier: fichier.name,
    contenu_b64: await enBase64(fichier),
  });
  return { ajoutees: compte?.ajoutees ?? 0, refusees: compte?.refusees ?? [] };
}

/** Spec 91 : où irait un fichier joint, sans rien écrire. */
export interface DepotPrevu {
  destination: "source" | "document" | "refuse";
  table: string | null;
  remplace: boolean;
}

export function prevoirDepot(
  projet: string,
  nomFichier: string,
  feuille?: string,
): Promise<DepotPrevu> {
  return appeler("prevoir_depot", {
    projet,
    nom_fichier: nomFichier,
    ...(feuille === undefined ? {} : { feuille }),
  });
}

export async function ajouterDocument(projet: string, fichier: File): Promise<DocumentFiche> {
  return appeler("ajouter_document", {
    projet,
    nom_fichier: fichier.name,
    contenu_b64: await enBase64(fichier),
  });
}

export function definirEntete(projet: string, id: string, entete: EnteteDocument): Promise<null> {
  return appeler("definir_entete", { projet, id, entete });
}

export function supprimerDocument(projet: string, id: string): Promise<null> {
  return appeler("supprimer_document", { projet, id });
}

/**
 * Texte extrait d'un document : `lire_document` (`projet`, `id`) rend la fiche et `texte`, à
 * plat (spec 17).
 */
export async function lireDocument(projet: string, id: string): Promise<string> {
  return (await lireDocumentEtPassages(projet, id)).texte;
}

/** Un passage d'un document, tel que `lire_document` le décrit : jamais son texte (spec 35). */
export interface PassageDocument {
  n: number;
  /** Titre de la section, vide sans titre. */
  section: string;
}

/** Texte extrait et passages d'un document (spec 35) ; sans `passages` du serveur : liste vide. */
export async function lireDocumentEtPassages(
  projet: string,
  id: string,
): Promise<{ texte: string; passages: PassageDocument[] }> {
  const { texte, passages } = await appeler<{ texte?: string; passages?: PassageDocument[] }>(
    "lire_document",
    { projet, id },
  );
  return { texte: texte ?? "", passages: Array.isArray(passages) ? passages : [] };
}

export function rejouer(
  projet: string,
  automatisation: string,
  corrections: Record<string, string> = {},
): Promise<ResultatRejeu> {
  return appeler("rejouer", { projet, automatisation, corrections });
}

// --- Spec 29 : lignage du chiffre et preuves (graphe `projet`, sans modèle) ---

export interface ChoixAnalyse {
  filtres?: string[];
  agregats?: string[];
  [cle: string]: unknown;
}

/** Une analyse lue pour l'onglet Preuves ou l'étape « Voir le résultat » (spec 29). */
export interface AnalyseLue {
  id: string;
  /** Spec 77 : table transformée de l'analyse `id` (`top_n`, `cumul`…), recalculée à la lecture. */
  transformation?: string;
  sql: string;
  description: string;
  choix: ChoixAnalyse;
  avertissements?: AvertissementAnalyse[];
  colonnes?: string[];
  lignes: LigneTableau[];
}

export interface PreuvesDisponibles {
  etat?: "disponibles";
  preuves: PreuveTexte[];
  provenance: ProvenanceSupport;
  confiance: ConfianceSupport;
  /** Chiffres repris de documents (spec 51), relus contre les documents du moment. */
  citations?: CitationPreuve[];
  analyses: AnalyseLue[];
  avertissements?: string[];
  origine?: OrigineVersion;
  publie_le?: string;
  textes_non_verifies?: TexteNonVerifie[];
  /** Constats de sens (spec 31) ; liste toujours rendue par le serveur. */
  sens?: ConstatSens[];
  /** Spec 74 : réserves démontrées des analyses citées, et informations neutres. */
  reserves?: Reserve[];
  eclairages?: Eclairage[];
}

export type ResultatPreuves = { etat: "non_disponibles" } | PreuvesDisponibles;

export function estPreuvesNonDisponibles(
  resultat: ResultatPreuves,
): resultat is { etat: "non_disponibles" } {
  return "etat" in resultat && resultat.etat === "non_disponibles";
}

/** Preuves, provenance, confiance et analyses figées d'une version d'un support (spec 29). */
export function lirePreuves(
  projet: string,
  support: string,
  version: number,
): Promise<ResultatPreuves> {
  return appeler("lire_preuves", { projet, support, version });
}

/** SQL, description, choix et tableau masqué d'une analyse du projet (spec 29). */
export function lireAnalyse(projet: string, analyse: string): Promise<AnalyseLue> {
  return appeler("lire_analyse", { projet, analyse });
}

/**
 * Spec 54 : texte du relais d'un fil, écrit par le code (sans modèle) depuis l'état du fil quitté.
 * Le texte est une donnée : à afficher en texte brut, jamais comme un message.
 */
export function preparerRelais(projet: string, fil: Record<string, unknown>): Promise<string> {
  return appeler("preparer_relais", { projet, fil });
}

/** Spec 50 : calendrier du projet, mois de début d'exercice (1 à 12) et début de semaine. */
export interface Calendrier {
  debut_exercice_mois: number;
  debut_semaine: "lundi" | "dimanche";
}

export function definirCalendrier(projet: string, calendrier: Calendrier): Promise<Calendrier> {
  return appeler("definir_calendrier", { projet, calendrier });
}

// --- Spec 30 : requêtes certifiées (graphe `projet`, sans modèle) ---

export type EtatRequeteCertifiee = "a_jour" | "cassee" | "a_relancer";

/** Une requête certifiée du projet (spec 30). Sans `etat`, elle compte comme `a_jour`. */
export interface RequeteCertifiee {
  id: string;
  question: string;
  sql: string;
  description: string;
  tables: string[];
  certifiee_le: string;
  etat?: EtatRequeteCertifiee;
  relancee_le?: string;
  /** Raison d'une requête `cassee`. */
  raison?: string;
}

/** État rendu pour une requête lors d'une relance (dépôt ou action `relancer_requetes`). */
export interface ResultatRelanceRequete {
  id: string;
  etat: EtatRequeteCertifiee;
  raison?: string;
}

/** Certifie une analyse existante avec sa question ; rend la requête écrite (spec 30). */
export function certifierRequete(
  projet: string,
  analyse: string,
  question: string,
): Promise<RequeteCertifiee> {
  return appeler("certifier_requete", { projet, analyse, question });
}

/** Retire la certification d'une analyse ; l'analyse calculée reste (spec 30). */
export function retirerCertification(projet: string, analyse: string): Promise<null> {
  return appeler("retirer_certification", { projet, analyse });
}

/** Relance les requêtes certifiées du projet et rend leur nouvel état (spec 30). */
export function relancerRequetes(projet: string): Promise<ResultatRelanceRequete[]> {
  return appeler("relancer_requetes", { projet });
}

// --- Spec 47 : finitions du support (versions, comparaison, restauration, méthode) ---

export type {
  ComparaisonVersions,
  DiffAnalyse,
  DiffTexte,
  EtatTexte,
  OrigineVersion,
  StructureComparaison,
};

/** Compare deux versions d'un support depuis leurs `rejeu.json` (spec 47). */
export function comparerVersions(
  projet: string,
  support: string,
  versionA: number,
  versionB: number,
): Promise<ComparaisonVersions> {
  return appeler("comparer_versions", {
    projet,
    support,
    version_a: versionA,
    version_b: versionB,
  });
}

/** Publie une nouvelle version (origine `restauration`) depuis une version antérieure (spec 47). */
export function restaurerVersion(
  projet: string,
  support: string,
  version: number,
): Promise<FicheSupport> {
  return appeler("restaurer_version", { projet, support, version });
}

/** Exporte la méthode Markdown d'une version d'un support (spec 47). */
export async function exporterMethode(
  projet: string,
  support: string,
  version: number,
): Promise<string> {
  const { markdown } = await appeler<{ markdown: string }>("exporter_methode", {
    projet,
    support,
    version,
  });
  return markdown;
}

// --- Spec 48 : aperçu des données d'une source (graphe `projet`, sans modèle) ---

/** Aperçu borné d'une source (50 lignes et 30 colonnes au plus, colonnes sensibles masquées). */
export interface ApercuSource {
  colonnes: string[];
  lignes: (Record<string, unknown> | unknown[])[];
}

/** Lit l'aperçu borné et masqué d'une source du projet (spec 48). */
export function apercuSource(projet: string, table: string): Promise<ApercuSource> {
  return appeler("apercu_source", { projet, table });
}

// --- Spec 32 : journal des corrections et cas témoin (graphe `projet`, sans modèle) ---

export type { CompteursJournal, ConstatSens, EvenementJournal, LectureJournal, NatureSens };

/** Compteurs (30 jours et depuis le début) et 50 derniers événements du journal local (spec 32). */
export function lireJournal(projet: string): Promise<LectureJournal> {
  return appeler("lire_journal", { projet });
}

/** Exporte un événement éligible dans `cas/AAAA-MM-JJ-n.json` et rend ce chemin relatif (spec 32). */
export function exporterCas(projet: string, evenement: EvenementJournal): Promise<string> {
  return appeler("exporter_cas", { projet, evenement });
}

// --- Specs 33 et 34 : modèles, coût, clés, connexions locales et projet sensible ---

export interface PrixModele {
  entree: number;
  sortie: number;
  cache_lu?: number;
}

export interface CapacitesModele {
  appel_outils: boolean | null;
  choix_outil: boolean | null;
  niveaux_raisonnement: string[];
  fenetre: number | null;
  sortie_max: number | null;
}

export interface RaisonnementModele {
  niveau: string | null;
  ignore: boolean;
}

export interface ModeleCatalogue {
  id: string;
  nom: string;
  /** Faux : modèle désactivé (spec 60) ; absent : actif. */
  actif?: boolean;
  /** Niveaux de réflexion de l'entrée (spec 60), quand elle les porte. */
  niveaux_reflexion?: string[];
  reflexion_defaut?: string | null;
  origine?: string;
  statut: "courant" | "ancien";
  cache: "explicite" | "automatique" | "aucun";
  prix: PrixModele | null;
  /** Spec 82 : date de relevé `AAAA-MM-JJ` quand le prix vient d'une fiche, sinon `null`/absent. */
  prix_releve?: string | null;
  capacites_inconnues: boolean;
  capacites: CapacitesModele;
  permis: boolean;
  locale: boolean;
  raisonnement: RaisonnementModele;
  /** Spec 73 : fournisseur du modèle (titre de son groupe dans les sélecteurs). */
  fournisseur: { id: string; nom: string };
  /** Spec 73 : fournisseur connecté et modèle actif. Faux : voir `raison`. */
  disponible: boolean;
  /** « clé absente », « clé refusée », « modèle désactivé » ou « fournisseur retiré ». */
  raison?: string | null;
}

export type EtatCleModele = "prete" | "refusee" | "erreur" | "non_testee";

export interface StatutCleModele {
  etat: EtatCleModele;
  teste_le: string | null;
  message: string;
}

/** Spec 94 : où en est le modèle par défaut, calculé par l'agent. */
export interface EtatDefaut {
  etat: "pret" | "a_choisir" | "indisponible" | "aucun_modele" | "aucun_fournisseur";
  /** Si `indisponible` : « clé absente », « clé refusée »… */
  raison: string | null;
  /** Vrai : fixé par `CONSTAT_MODEL`, l'app ne peut pas le changer. */
  fixe: boolean;
}

export interface ListeModeles {
  modeles: ModeleCatalogue[];
  fichier_utilisateur: "absent" | "lu" | "illisible";
  /** `id` en usage ; valeur de repli du code tant que rien n'est choisi (voir `defaut_etat`). */
  defaut: string;
  /** Absent (ancien serveur) : `pret`. */
  defaut_etat?: EtatDefaut;
  niveau_raisonnement: string | null;
  budget_cout_par_fil: number | null;
  /** Taille du contexte au-delà de laquelle le relais est proposé (spec 54) ; absent : 60 000. */
  seuil_relais_tokens?: number;
  cles: Record<string, StatutCleModele>;
  /** Vrai : `CONSTAT_MODELES_PERMIS` fixe la liste des modèles permis (spec 60). */
  permis_fixes?: boolean;
}

/** Manifeste des modèles, capacités, défaut, raisonnement et état en mémoire des clés (spec 33). */
export function listerModeles(): Promise<ListeModeles> {
  return appeler("lister_modeles");
}

// --- Spec 60 : catalogue de modèles d'un fournisseur ---

/** Un natif (`anthropic`…) ou, depuis la spec 72, tout fournisseur configuré. */
export type FournisseurCatalogue = string;

/** Une entrée du catalogue d'un fournisseur (à ne pas confondre avec `ModeleCatalogue`). */
export interface EntreeCatalogue {
  id: string;
  nom: string;
  contexte: number | null;
  /** Vrai, faux ou inconnu (null). */
  outils: boolean | null;
  niveaux_reflexion: string[];
  reflexion_defaut: string | null;
  /** Dollars par million de tokens ; absent ou null quand le prix est inconnu. */
  prix?: PrixModele | null;
  actif: boolean;
}

export interface ErreurCatalogue {
  classe: string;
  message: string;
  reessayable: boolean;
  remise_a: string | null;
}

export interface CatalogueFournisseur {
  fournisseur: FournisseurCatalogue;
  mis_a_jour: string | null;
  modeles: EntreeCatalogue[];
  erreur: ErreurCatalogue | null;
}

/** Catalogue d'un fournisseur ; `actualiser` interroge le fournisseur (clé requise). */
export function catalogueFournisseur(
  fournisseur: FournisseurCatalogue,
  actualiser: boolean,
): Promise<CatalogueFournisseur> {
  return appeler("catalogue_fournisseur", { fournisseur, actualiser });
}

/** Fixe la liste complète des modèles actifs d'un fournisseur ; un refus lève `ErreurProjet`. */
export function definirModelesActifs(
  fournisseur: FournisseurCatalogue,
  actifs: string[],
): Promise<ListeModeles> {
  return appeler("definir_modeles_actifs", { fournisseur, actifs });
}

/** Définit le modèle d'un projet ; chaîne vide efface le choix (spec 33). */
export function definirModeleProjet(
  projet: string,
  modele: string,
): Promise<{ projet: string; modele: string | null }> {
  return appeler("definir_modele_projet", { projet, modele });
}

export interface GroupeUsage {
  entree: number;
  cache_lu: number;
  cache_ecrit: number;
  sortie: number;
  cout: number | null;
  appels: number;
}

export interface RapportUsage {
  total: GroupeUsage;
  par_jour: Record<string, GroupeUsage>;
  par_modele: Record<string, GroupeUsage>;
  par_projet: Record<string, GroupeUsage>;
  par_support: Record<string, GroupeUsage>;
  part_cache: number;
  estime: boolean;
}

/** Totaux du journal d'usage entre deux jours inclus (`AAAA-MM-JJ`, spec 33). */
export function lireUsage(depuis: string, jusquA: string): Promise<RapportUsage> {
  return appeler("lire_usage", { depuis, jusqu_a: jusquA });
}

export interface ResultatTestCle {
  etat: EtatCleModele | "refuse";
  teste_le: string | null;
  message: string;
  rejets: string[];
}

/**
 * Teste une clé de modèle via le graphe `assistant` (entrée `tester_cle`, décision 0014).
 * Jamais appelé automatiquement : au clic uniquement. La clé n'est jamais transmise ni rendue.
 */
export async function testerCle(cible: string): Promise<ResultatTestCle> {
  let sortie: unknown;
  try {
    sortie = await obtenirClient().runs.wait(null, ASSISTANT_ASSISTANT_ID, {
      input: { assistant: "tester_cle", cible },
    });
  } catch {
    throw new ErreurProjet(
      "Le serveur de l'agent ne répond pas. Vérifie qu'il tourne sur " + AGENT_URL + ".",
      true,
    );
  }
  const reponse = sortie as Partial<ResultatTestCle> | null;
  if (!reponse || typeof reponse.etat !== "string") {
    throw new ErreurProjet("Réponse inattendue de l'assistant.");
  }
  return {
    etat: reponse.etat,
    teste_le: reponse.teste_le ?? null,
    message: reponse.message ?? "",
    rejets: reponse.rejets ?? [],
  };
}

export interface ModeleConnexion {
  id: string;
  nom: string;
  outils: boolean;
  fenetre: number | null;
  sortie_max: number | null;
}

export interface ConnexionDeclaree {
  nom: string;
  adresse: string;
  variable_cle: string | null;
  modeles: ModeleConnexion[];
  locale: boolean;
  cle: "configuree" | "manquante" | "sans_cle";
}

export interface ListeConnexions {
  connexions: ConnexionDeclaree[];
  fichier: "absent" | "lu" | "illisible";
}

/** Connexions compatibles déclarées dans `connexions.json`, sans aucune valeur de clé (spec 34). */
export function listerConnexions(): Promise<ListeConnexions> {
  return appeler("lister_connexions");
}

// --- Spec 72 : fournisseurs (graphe `projet`, sans aucune clé en entrée) ---

export type SorteFournisseur = "natif" | "prereglage" | "personnalise" | "fichier";

/** Dernier test d'un fournisseur depuis le démarrage du serveur. */
export interface TestFournisseur {
  etat: string;
  classe: string | null;
  teste_le: string | null;
  message: string;
}

/** Une carte de la rubrique Fournisseurs : présence, source et fin de la clé, jamais sa valeur. */
export interface CarteFournisseur {
  id: string;
  nom: string;
  sorte: SorteFournisseur;
  adresse: string | null;
  locale: boolean;
  cle_requise: boolean;
  cle: { presente: boolean; source: "trousseau" | "environnement" | null; fin: string | null };
  test: TestFournisseur | null;
  modeles_actifs: number;
  connecte: boolean;
  variable_cle?: string | null;
  page_cles?: string | null;
}

/** Un fournisseur du registre que l'on peut encore ajouter. */
export interface TuileFournisseur {
  id: string;
  nom: string;
  sorte: SorteFournisseur;
  adresse: string | null;
  locale: boolean;
  cle_requise: boolean;
  variable_cle: string | null;
  page_cles: string | null;
}

export interface ListeFournisseurs {
  fournisseurs: CarteFournisseur[];
  tuiles: TuileFournisseur[];
  /** Connexions de `connexions.json` écartées : identifiant déjà pris. */
  ignores: { id: string; raison: string }[];
  /** État de `fournisseurs.json`. */
  fichier?: "absent" | "lu" | "illisible";
}

export function listerFournisseurs(): Promise<ListeFournisseurs> {
  return appeler("lister_fournisseurs");
}

/** Ajoute un personnalisé ou un préréglage local ; rend la liste relue. */
export function ajouterFournisseur(
  id: string,
  nom: string,
  adresse: string,
  cleRequise: boolean,
): Promise<ListeFournisseurs> {
  return appeler("ajouter_fournisseur", { id, nom, adresse, cle_requise: cleRequise });
}

/** Change l'adresse d'un personnalisé ; rend la liste relue. */
export function modifierAdresse(id: string, adresse: string): Promise<ListeFournisseurs> {
  return appeler("modifier_adresse", { id, adresse });
}

/** Retire un personnalisé ou un préréglage local (la clé est retirée avant, par la route). */
export function retirerFournisseur(id: string): Promise<ListeFournisseurs> {
  return appeler("retirer_fournisseur", { id });
}

/** Active ou désactive le mode « projet sensible » dans `projet.json` (spec 34). */
export function definirSensibilite(
  projet: string,
  sensible: boolean,
): Promise<{ projet: string; sensible: boolean }> {
  return appeler("definir_sensibilite", { projet, sensible });
}

// --- Spec 32 : avis de l'utilisateur (graphe `projet`, sans modèle) ---

export type SensAvis = "haut" | "bas";
export type CibleAvis = "reponse" | "support";

export type DemandeAvis =
  | {
      projet: string;
      avis: SensAvis;
      cible: "reponse";
      fil?: string | null;
      message: string;
      motif?: string;
    }
  | {
      projet: string;
      avis: SensAvis;
      cible: "support";
      support: string;
      version: number;
      motif?: string;
    };

export interface ResultatAvis {
  avis: SensAvis;
  motif: string;
  message: string | null;
  cible: CibleAvis;
  support?: string;
  version?: number;
}

/** Enregistre un avis pouce haut ou pouce bas dans le journal local du projet (spec 32). */
export function donnerAvis(demande: DemandeAvis): Promise<ResultatAvis> {
  const { projet, avis, cible, motif = "" } = demande;
  if (cible === "reponse") {
    return appeler("donner_avis", {
      projet,
      avis,
      cible,
      message: demande.message,
      motif,
      ...(demande.fil ? { fil: demande.fil } : {}),
    });
  }
  return appeler("donner_avis", {
    projet,
    avis,
    cible,
    support: demande.support,
    version: demande.version,
    motif,
  });
}

// --- Spec 42 : batteries Jev du tour et du dépôt, en mode ombre (graphe `projet`, sans modèle) ---

/** Les six décisions de la spec 42, plus la composition d'un graphique (spec 56) et la trame (spec 112). */
export type CleDecisionJev =
  | "nature"
  | "a_enregistrer"
  | "doublon"
  | "skill"
  | "trame"
  | "sensible"
  | "role"
  | "additivite"
  | "composition"
  | "gabarit";

export interface EcartDecisionJev {
  cible: string | null;
  reponse: string | boolean | null;
  probabilite: number | null;
}

export interface BilanDecisionJev {
  reponses: number;
  /** Part entre 0 et 1 des réponses de Jev en accord avec le code (0 sans réponse). */
  part_accords: number;
  /** Écarts du plus récent au plus ancien (200 au plus). */
  ecarts: EcartDecisionJev[];
}

export type DecisionsJevProjet = Record<CleDecisionJev, BilanDecisionJev>;

/** Par décision Jev, nombre de réponses journalisées, part d'accords et liste des écarts (spec 42). */
export function lireDecisionsJev(projet: string): Promise<DecisionsJevProjet> {
  return appeler("lire_decisions_jev", { projet });
}

// --- Spec 41 : contexte du projet tel que reçu par le modèle (graphe `projet`, sans modèle) ---

export interface SectionContexteProjet {
  caracteres: number;
  etat: "complete" | "reduite" | "coupee" | "vide";
  niveau?: string | null;
  manquants?: number | null;
  budget: number;
}

export interface ContexteProjetLu {
  /** Tête du projet telle que le modèle la recevrait maintenant (texte brut, données du projet). */
  contexte: string;
  /** État et budget de chaque section, dans l'ordre de la tête. */
  sections: Record<string, SectionContexteProjet>;
}

/** Tête du projet telle que le modèle la recevrait maintenant et état de ses sections (spec 41). */
export function lireContexte(projet: string): Promise<ContexteProjetLu> {
  return appeler("lire_contexte", { projet });
}
