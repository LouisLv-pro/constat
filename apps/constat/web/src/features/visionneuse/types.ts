// Support tel que `lire_support` le rend (spec 55, « Forme de `support.json` » et « Lecture ») :
// la structure résolue par Python, où chaque graphique porte en plus ses `donnees`, prêtes à
// dessiner. Le web ne décide rien : il dessine `composition`, `encodage`, `donnees` et
// `mise_en_avant`.

export type Composition =
  | "chiffre_cle"
  | "rangee_kpi"
  | "barres"
  | "barres_groupees"
  | "barres_empilees"
  | "courbe"
  | "contributions"
  | "kpi_tendance"
  | "barres_courbe"
  | "cascade"
  | "realise_objectif"
  | "tableau"
  | "anneau"
  | "barres_classees"
  | "aire"
  | "pente"
  | "carte_chaleur"
  | "petits_multiples"
  | "nuage"
  | "escalier"
  | "intervalles";

export type ChoisiePar = "regle" | "modele" | "jev" | "utilisateur";

/** Spec 78 : les gabarits narratifs d'une diapositive de contenu. */
export type GabaritNarratif =
  "synthese" | "chiffre_heros" | "preuve" | "comparaison" | "recommandation";

export type Disposition =
  | "rangee"
  | "heros"
  | "graphique"
  | "graphique_commentaire"
  | "graphique_encadres"
  | "deux_graphiques"
  | "pleine_largeur"
  | "actions_leviers";

export type Etiquettes = "directes" | "legende";

/** Spec 87 : format d'écriture d'un grand nombre, décidé par Python. */
export type FormatChiffre = "compact";

/** Spec 78 : une cellule désignée, lue à l'affichage (valeur `null` si masquée). */
export interface Encadre {
  analyse: string;
  colonne: string;
  ligne: number;
  valeur: number | null;
  libelle: string | null;
  /** Période de la ligne, si l'analyse est datée : elle donne le sens de l'écart (Python). */
  periode?: string;
  unite?: string | null;
  /** Spec 87 : notation compacte (« 16,9 M € ») décidée par Python ; absente : écriture entière. */
  format?: FormatChiffre;
}

/** Spec 78 : écart annoté entre deux encadrés de la même colonne. */
export interface EcartEncadres {
  analyse: string;
  colonne: string;
  valeur: number | null;
  unite?: string | null;
}

/** Spec 78 : le chiffre héros calculé à la lecture. */
export interface Heros {
  valeur: number | null;
  periode: string | null;
  ecart: number | null;
  evolution_pct: number | null;
  unite?: string | null;
  /** Spec 87 : notation compacte décidée par Python. */
  format?: FormatChiffre;
}

/** Spec 78 : borne commune aux deux graphiques d'une comparaison. */
export interface Echelle {
  min: number | null;
  max: number | null;
}

export type Polarite =
  "HIGHER_IS_BETTER" | "LOWER_IS_BETTER" | "TARGET_BASED" | "NEUTRAL_CATEGORICAL";

/** Valeur d'une cellule de texte masquée (spec 55) ; une cellule de nombre masquée vaut `null`. */
export const CELLULE_MASQUEE = "•••";

export interface Encodage {
  categorie: string | null;
  valeurs: string[];
  serie: string | null;
  /** Unité par colonne de valeur, ou par nom de série quand `serie` pivote les lignes. */
  unites: Record<string, string | null>;
  /** `realise_objectif` (spec 57) : la colonne de l'objectif, seconde de `valeurs`. */
  objectif?: string | null;
  /** Spec 76 : colonne de part affichée comme étiquette après la valeur. */
  etiquette?: string | null;
  /** Spec 87 : libellé de chaque colonne dessinée, décidé par Python (absent des versions anciennes). */
  libelles?: Record<string, string>;
  /**
   * Spec 86 : décimales au plus de chaque colonne dessinée (valeurs, étiquette, objectif), de 0 à
   * 3, décidées par Python pour que deux valeurs distinctes aient deux étiquettes distinctes.
   * Absent d'une version publiée avant la spec.
   */
  decimales?: Record<string, number>;
  /** Spec 113 : borne basse et borne haute de chaque estimation dessinée. */
  bornes?: Record<string, [string, string]>;
  /** Spec 113 : colonnes de repère dessinées. */
  reperes?: string[];
}

/** Spec 113 : une valeur constante de l'analyse, dessinée en pointillé. */
export interface Repere {
  libelle: string;
  valeur: number;
}

/** Spec 113 : traits communs à une courbe et à un nuage. Absents d'une version d'avant. */
export interface Traits {
  reperes?: Repere[];
  /** Libellé de la droite `y = x`, quand Python juge qu'elle a un sens. */
  diagonale?: string;
}

/**
 * `barres`, `barres_groupees`, `barres_empilees`, `courbe`, `escalier`, `contributions`, et
 * `barres_courbe` (spec 57 : `series[0]` en barres sur l'axe de gauche, `series[1]` en courbe à
 * droite).
 */
export interface DonneesSeries extends Traits {
  categories: string[];
  series: { nom: string; valeurs: (number | null)[] }[];
  /** Spec 76 : valeurs de la colonne de part, alignées sur `categories`. */
  etiquettes?: (number | null)[];
  /**
   * Spec 113 : axe numérique, une valeur croissante par catégorie. `relie` : une série par
   * modalité, dont les points se relient malgré les abscisses où elle n'a pas de valeur.
   */
  axe?: { valeurs: number[]; libelle: string; unite: string | null; relie?: boolean };
  /** Spec 113 : bande d'incertitude de la série de rang `serie`, alignée sur `categories`. */
  bandes?: { serie: number; bas: (number | null)[]; haut: (number | null)[] }[];
}

/** `anneau` (spec 76) : une part du total par secteur, en pourcentage sur 100. */
export interface DonneesAnneau extends DonneesSeries {
  parts_pct: number[];
}

/**
 * `tableau` : cellules en texte, affichées telles quelles (le web ne sait pas qu'un code postal
 * n'est pas un nombre) ; une cellule qui a la forme d'un nombre est seulement alignée à droite.
 * `restantes` : lignes coupées par Python au-delà de `MAX_LIGNES_TABLEAU_SUPPORT`.
 */
export interface DonneesTableau {
  colonnes: string[];
  lignes: string[][];
  restantes: number;
}

/** `chiffre_cle`, et chaque tuile de `rangee_kpi` (la tuile i correspond à `valeurs[i]`). */
export interface Tuile {
  libelle: string | null;
  valeur: number | null;
  /** Spec 87 : notation compacte décidée par Python. */
  format?: FormatChiffre;
}

/**
 * `kpi_tendance` (spec 57) : la dernière valeur non nulle, sa période, l'écart avec la valeur non
 * nulle précédente (absolu, et en pourcentage dans `evolution_pct` : 5,2 pour + 5,2 %, nul quand
 * la précédente vaut 0 ou manque), et la série entière pour la courbe. Tout est calculé par Python.
 */
export interface DonneesKpiTendance {
  libelle: string | null;
  periode: string | null;
  valeur: number | null;
  precedente: number | null;
  ecart: number | null;
  evolution_pct: number | null;
  categories: string[];
  valeurs: (number | null)[];
}

/** Total d'une cascade : libellé de la période (ou « Départ », « Arrivée ») et sa valeur. */
export interface TotalCascade {
  libelle: string;
  valeur: number | null;
}

/** `cascade` (spec 57) : du total de départ au total d'arrivée, une étape par contribution. */
export interface DonneesCascade {
  depart: TotalCascade;
  etapes: { categorie: string; valeur: number | null }[];
  arrivee: TotalCascade;
}

/**
 * `realise_objectif` (spec 57) : une entrée par catégorie (une seule, sans catégorie, quand
 * `categories` est vide). `atteinte_pct` en pourcentage (92 pour 92 %), nul quand l'objectif
 * vaut 0 ou manque.
 */
export interface DonneesRealiseObjectif {
  categories: string[];
  realise: (number | null)[];
  objectif: (number | null)[];
  atteinte_pct: (number | null)[];
}

/** `pente` (spec 77) : deux périodes, une ligne par catégorie de `debut` à `fin`. */
export interface DonneesPente {
  debut: string | null;
  fin: string | null;
  lignes: { categorie: string; debut: number | null; fin: number | null }[];
}

/**
 * `carte_chaleur` (spec 77) : `valeurs[i][j]` est la case de `lignes[i]` et `colonnes[j]`, `null`
 * quand la case est absente. `min` et `max` sont calculés par Python (échelle commune).
 */
export interface DonneesCarteChaleur {
  lignes: string[];
  colonnes: string[];
  valeurs: (number | null)[][];
  min: number | null;
  max: number | null;
}

/** `petits_multiples` (spec 77) : un panneau par modalité, une échelle (`min`, `max`) commune. */
export interface DonneesPetitsMultiples {
  categories: string[];
  panneaux: { nom: string; valeurs: (number | null)[] }[];
  min: number | null;
  max: number | null;
}

/** `nuage` (spec 77) : un point par ligne, deux mesures l'une contre l'autre. */
export interface DonneesNuage extends Traits {
  points: { libelle: string; x: number | null; y: number | null }[];
  /** Libellés des axes (première et seconde mesure). */
  axes?: { x: string; y: string };
}

/** `intervalles` (spec 113) : une estimation et ses bornes par catégorie, et la valeur de repère. */
export interface DonneesIntervalles {
  lignes: {
    categorie: string;
    valeur: number | null;
    bas: number | null;
    haut: number | null;
  }[];
  repere: Repere | null;
}

interface GraphiqueCommun {
  chemin: string;
  analyse: string;
  candidates: Composition[];
  choisie_par: ChoisiePar;
  encodage: Encodage;
  mise_en_avant: string | null;
  /** Description de l'analyse, masquée et coupée par Python, ajoutée à la lecture (spec 55). */
  libelle?: string | null;
  /** Spec 77 : transformation appliquée par Python à la table (`top_n`, `cumul`…). */
  transformation?: string;
  /** Spec 78 : étiquettes directes ou légende, décidées par Python. */
  etiquettes?: Etiquettes;
}

export type CompositionSeries = Exclude<
  Composition,
  | "chiffre_cle"
  | "rangee_kpi"
  | "tableau"
  | "kpi_tendance"
  | "cascade"
  | "realise_objectif"
  | "anneau"
  | "pente"
  | "carte_chaleur"
  | "petits_multiples"
  | "nuage"
  | "intervalles"
>;

export type Graphique =
  | (GraphiqueCommun & { composition: CompositionSeries; donnees: DonneesSeries })
  | (GraphiqueCommun & { composition: "anneau"; donnees: DonneesAnneau })
  | (GraphiqueCommun & { composition: "tableau"; donnees: DonneesTableau })
  | (GraphiqueCommun & { composition: "chiffre_cle"; donnees: Tuile })
  | (GraphiqueCommun & { composition: "rangee_kpi"; donnees: Tuile[] })
  | (GraphiqueCommun & { composition: "kpi_tendance"; donnees: DonneesKpiTendance })
  | (GraphiqueCommun & { composition: "cascade"; donnees: DonneesCascade })
  | (GraphiqueCommun & { composition: "realise_objectif"; donnees: DonneesRealiseObjectif })
  | (GraphiqueCommun & { composition: "pente"; donnees: DonneesPente })
  | (GraphiqueCommun & { composition: "carte_chaleur"; donnees: DonneesCarteChaleur })
  | (GraphiqueCommun & { composition: "petits_multiples"; donnees: DonneesPetitsMultiples })
  | (GraphiqueCommun & { composition: "nuage"; donnees: DonneesNuage })
  | (GraphiqueCommun & { composition: "intervalles"; donnees: DonneesIntervalles });

export interface DiapositiveCouverture {
  gabarit: "couverture";
  chemin: string;
  /** Spec 88 : période des données (« janvier 2023 à décembre 2025 »), calculée par Python. */
  periode?: string | null;
  /** Spec 88 : logo dans une pastille blanche (contraste sous 3:1 sur le fond). */
  pastille?: boolean;
}

export interface DiapositiveSommaire {
  gabarit: "sommaire";
  chemin: string;
  sections: string[];
}

export interface DiapositiveIntercalaire {
  gabarit: "intercalaire";
  chemin: string;
  titre: string;
}

/** Une preuve à deux graphiques est le gabarit `comparaison`.
 * Spec 78 : les gabarits narratifs (synthese, chiffre_heros, preuve avec encadrés,
 * comparaison, recommandation) partagent une disposition et des encadrés lus. */
interface DiapositiveContenu {
  chemin: string;
  titre: string;
  sous_titre?: string | null;
  commentaire?: string | null;
  cle: boolean;
  annexe: boolean;
  polarite: Polarite | null;
  mesure: string | null;
  graphiques: Graphique[];
  disposition?: Disposition;
  encadres?: Encadre[];
  ecart_encadres?: EcartEncadres;
  points?: string[];
  /** Spec 77, diapositive répétée : la valeur de la colonne de répétition (surtitre). */
  modalite?: string | null;
  /** Spec 77 : rang (à partir de 0) de la modalité ; le chemin reste celui de la demande. */
  repetition?: number;
}

export interface DiapositivePreuve extends DiapositiveContenu {
  gabarit: "preuve";
  sous_titre: string | null;
  commentaire: string | null;
}

export interface DiapositiveSynthese extends DiapositiveContenu {
  gabarit: "synthese";
  commentaire?: string | null;
  encadres: Encadre[];
  points: string[];
}

export interface DiapositiveChiffreHeros extends DiapositiveContenu {
  gabarit: "chiffre_heros";
  heros: Heros;
}

export interface DiapositiveComparaison extends DiapositiveContenu {
  gabarit: "comparaison";
  echelle?: Echelle;
}

export interface DiapositiveRecommandation extends DiapositiveContenu {
  gabarit: "recommandation";
  points: string[];
  encadres: Encadre[];
}

export interface DiapositiveConclusion {
  gabarit: "conclusion";
  chemin: string;
  actions: string[];
}

export type Diapositive =
  | DiapositiveCouverture
  | DiapositiveSommaire
  | DiapositiveIntercalaire
  | DiapositivePreuve
  | DiapositiveSynthese
  | DiapositiveChiffreHeros
  | DiapositiveComparaison
  | DiapositiveRecommandation
  | DiapositiveConclusion;

/**
 * Marque figée dans la version. Clés de `couleurs` et `polices` : celles de `marque.json`
 * (`primary`, `text`, `background`, `accent` ; `heading`, `body`). `series` : la palette calculée
 * par Python (`marque.palette`) ; vide, la palette par défaut de DESIGN.md.
 */
export interface Marque {
  nom: string | null;
  sombre: boolean;
  couleurs: { primary?: string; text?: string; background?: string; accent?: string };
  polices: { heading?: string; body?: string };
  series: string[];
  logo: string | null;
}

/**
 * Spec 93 : un bloc du compte rendu, dimensionné par Python (`compte_rendu.py`). Il désigne une
 * diapositive (`chemin`, `repetition`) et ne porte aucune valeur. `lignes` : lignes à montrer de
 * chaque texte, 0 pour un texte absent.
 */
export interface BlocPage {
  type: "entete" | "synthese" | "section" | "constat" | "suites";
  chemin: string;
  repetition?: number;
  largeur: number;
  hauteur: number;
  lignes?: { titre?: number; sous_titre?: number; commentaire?: number; points?: number[] };
  /** Hauteur réservée au titre et au sous-titre d'un constat, égale pour deux constats voisins. */
  titres?: number;
  /** Taille de chaque graphique du constat ; `null` : aucun. */
  graphique?: { largeur: number; hauteur: number } | null;
  /** Ce qui est à droite du graphique ; `null` : encadrés au-dessus, commentaire dessous. */
  a_cote?: "tout" | "encadres" | null;
}

/** Une pagination : pages, rangées, blocs, et les constats qui n'y tiennent pas. */
export interface Pagination {
  pages: { rangees: { hauteur: number; blocs: BlocPage[] }[] }[];
  hors_page: { chemin: string; titre: string }[];
}

/** Les trois paginations d'un support ; `demandee` suit le nombre de pages de la demande. */
export interface CompteRendu {
  demandee: Pagination;
  une_page: Pagination;
  toutes: Pagination;
}

export interface Support {
  /** 1 : sans transformation ni répétition ; 2 : spec 77. Le web lit les deux. */
  format: 1 | 2;
  titre: string;
  sous_titre: string | null;
  marque: Marque | null;
  /** Déjà montrés par la fiche ; la visionneuse ne les affiche pas. */
  avertissements?: { code: string; chemin: string }[];
  diapositives: Diapositive[];
  /** Spec 93 : mise en page demandée ; absente : diaporama. */
  mise_en_page?: { forme: "compte_rendu"; pages: number | null };
  /** Spec 93 : le même contenu en pages A4, paginé par Python à la lecture. */
  compte_rendu?: CompteRendu;
}

/** Réponse de `lire_support` : le support et la copie du logo de la version en adresse `data:`. */
export interface LectureSupport {
  support: Support;
  logo: string | null;
}
