// Spec 29 : lignage du chiffre et preuves. Logique pure pour le badge de confiance, le regroupement
// des preuves par diapositive et la mise en forme des tableaux en CSV.

export type EtatPreuve = "retrouve" | "exempte" | "absent" | "cite";
export type ConfianceSupport = "verifie" | "verifie_avec_citations" | "a_verifier" | "non_verifie";
export type NatureSens = "direction" | "superlatif" | "pic" | "cause";
/** Spec 74, décision 0022 : `demontre` = réserve, `contexte` = éclairage, le reste ne s'affiche pas. */
export type ClasseAvertissement = "demontre" | "hypothese" | "contexte" | "consigne";

/** Constat de sens sur un texte d'un support (spec 31) ; `classe` est posée à la lecture (spec 74). */
export interface ConstatSens {
  chemin: string;
  nature: NatureSens;
  constat: string;
  origine?: "jev";
  classe?: ClasseAvertissement;
}

/** Spec 74 : une réserve démontrée sur une analyse citée, avec ce qu'elle touche. */
export interface Reserve {
  code: string;
  phrase: string;
  detail: string;
  analyse: string;
  diapositives: { chemin: string; annexe: boolean }[];
  /** Les nombres retrouvés des textes de ces diapositives dont une cellule vient de l'analyse. */
  chiffres: string[];
}

/** Spec 74 : une information neutre (même mois de l'an passé, document périmé). */
export interface Eclairage {
  code: string;
  phrase: string;
  detail?: string;
  analyse?: string;
}

/** Une réserve compte au badge si une diapositive hors annexe la porte (ou si on ne sait pas où). */
export function reserveCompte(reserve: Reserve): boolean {
  return reserve.diapositives.length === 0 || reserve.diapositives.some((d) => !d.annexe);
}

/** Un constat de sens démontré (spec 74) : seul celui-là est une réserve. */
export const sensDemontre = (constat: ConstatSens): boolean => constat.classe === "demontre";

/** Le nombre de réserves d'une fiche : réserves comptées au badge et constats de sens démontrés. */
export function nombreReserves(fiche: { reserves?: Reserve[]; sens?: ConstatSens[] }): number {
  return (
    (fiche.reserves ?? []).filter(reserveCompte).length +
    (fiche.sens ?? []).filter(sensDemontre).length
  );
}

export interface CellulePreuve {
  analyse: string;
  colonne: string;
  ligne: number;
  repere: Record<string, string>;
}

export interface NombrePreuve {
  nombre: string;
  etat: EtatPreuve;
  cellules?: CellulePreuve[];
  plusieurs?: boolean;
  raison?: string;
}

export interface PreuveTexte {
  chemin: string;
  nombres: NombrePreuve[];
}

export interface AvertissementAnalyse {
  code: string;
  texte: string;
  /** Posée à la lecture (spec 74). */
  classe?: ClasseAvertissement;
}

export interface SourceProvenance {
  table: string;
  depose_le: string | null;
  empreinte: string;
  lignes: number;
  date_max: string | null;
}

export interface AnalyseProvenance {
  id: string;
  calculee_le: string | null;
  certifiee: boolean;
  avertissements: AvertissementAnalyse[];
}

export interface OutilsSupport {
  duckdb: string;
  /** Absent d'une fiche publiée avant la spec 55 (elle portait `kit_charts`). */
  rendu?: string;
}

/** « DuckDB 1.2.0 · constat 0.4.0 » : `rendu` porte la version de constat, nommée ou non. */
export function libelleOutils(outils: OutilsSupport): string {
  const rendu = typeof outils.rendu === "string" ? outils.rendu.trim() : "";
  const constat = rendu === "" || /^constat\b/i.test(rendu) ? rendu : `constat ${rendu}`;
  return [`DuckDB ${outils.duckdb}`.trim(), constat || "constat"].join(" · ");
}

export interface ProvenanceSupport {
  sources: SourceProvenance[];
  analyses: AnalyseProvenance[];
  /** Versions de DuckDB et du moteur de rendu de constat (spec 55). */
  outils: OutilsSupport;
  /** Documents cités (spec 51), absents s'il n'y en a aucun. */
  documents?: DocumentProvenance[];
}

/** Chiffre repris d'un document (spec 51). `nombre` est écrit tel que dans le texte. */
export interface CitationPreuve {
  chemin: string;
  nombre: string;
  document: string;
  passage: number;
  /** Faux si le document est supprimé ou ne porte plus le nombre. */
  tient?: boolean;
}

export interface DocumentProvenance {
  id: string;
  titre: string;
  depose_le: string | null;
  perime: boolean;
  supprime?: boolean;
}

/** Lien vers un passage de la rubrique Connaissances (aucun texte de passage n'est rendu). */
export interface LienPassage {
  rubrique: "connaissances";
  document: string;
  passage: number;
}

export interface FicheConfiance {
  confiance?: ConfianceSupport;
  preuves?: PreuveTexte[];
  /** Citations de documents (spec 51) ; absentes s'il n'y en a aucune et sur l'artefact du fil. */
  citations?: CitationPreuve[];
  provenance?: {
    analyses: { id: string; avertissements: AvertissementAnalyse[] }[];
    documents?: DocumentProvenance[];
  };
  textes_non_verifies?: { nombres: (string | number)[] }[];
  /** Constats de sens de la version (spec 31) ; absents s'il n'y en a aucun. */
  sens?: ConstatSens[];
  /** Spec 74 : réserves et éclairages lus avec la fiche. */
  reserves?: Reserve[];
  eclairages?: Eclairage[];
}

export interface LignePreuve {
  nombre: string;
  etat: EtatPreuve;
  detail: string;
  cellules: CellulePreuve[];
  plusieurs: boolean;
  /** Présent pour un nombre `cite` rattaché à sa citation (spec 51). */
  lienPassage?: LienPassage;
  /** Faux quand la citation ne tient plus (document supprimé ou sans le nombre). */
  citationTient?: boolean;
}

export interface TextePreuveGroupe {
  chemin: string;
  champ: string;
  nombres: LignePreuve[];
  /** Constats de sens rattachés à ce texte (spec 31), liste vide sinon. */
  sens: ConstatSens[];
}

export interface GroupePreuves {
  cle: string;
  textes: TextePreuveGroupe[];
}

export type LigneTableau = Record<string, unknown> | unknown[];

const RE_DIAPOSITIVE = /^(sections\[\d+\]\.diapositives\[\d+\])\.(.+)$/;
const RE_CLE_DIAPOSITIVE = /^sections\[(\d+)\]\.diapositives\[(\d+)\]$/;
const RE_SECTION = /^sections\[(\d+)\]\.(.+)$/;
const RE_CONCLUSION = /^conclusion\[(\d+)\]$/;
const RE_ELEMENT = /^(points|encadres)\[(\d+)\]$/;

function pluriel(nombre: number, singulier: string, plurielTexte: string): string {
  return `${nombre} ${nombre === 1 ? singulier : plurielTexte}`;
}

/**
 * Texte du badge de confiance de l'en-tête du support, lu dans la fiche de la version affichée.
 * Une version antérieure à la spec n'a pas `confiance`.
 */
export function libelleConfiance(fiche: FicheConfiance): string {
  if (!fiche.confiance) return "Preuves non disponibles pour cette version";

  if (fiche.confiance === "verifie") {
    const analyses = fiche.provenance?.analyses.length;
    if (analyses && analyses > 0) {
      return `Chiffres vérifiés, ${pluriel(analyses, "analyse", "analyses")}`;
    }
    return "Chiffres vérifiés";
  }

  if (fiche.confiance === "verifie_avec_citations") {
    const nombre =
      fiche.citations?.length ??
      (fiche.preuves ?? []).reduce(
        (somme, preuve) => somme + preuve.nombres.filter((n) => n.etat === "cite").length,
        0,
      );
    if (nombre === 1) return "Chiffres vérifiés ; 1 repris d'un document";
    if (nombre > 1) return `Chiffres vérifiés ; ${nombre} repris de documents`;
    return "Chiffres vérifiés ; certains repris de documents";
  }

  if (fiche.confiance === "a_verifier") {
    // Spec 74 : seules les réserves se comptent (jamais les hypothèses ni les consignes).
    const reserves = nombreReserves(fiche);
    if (reserves > 0) return `À vérifier : ${pluriel(reserves, "réserve", "réserves")}`;
    return "À vérifier";
  }

  // Les textes saisis d'abord, comme le bloc « Réserves » : les preuves comptent aussi la reprise
  // d'un titre dans la synthèse.
  const saisis = (fiche.textes_non_verifies ?? []).reduce(
    (somme, texte) => somme + texte.nombres.length,
    0,
  );
  const absents =
    saisis > 0
      ? saisis
      : (fiche.preuves ?? []).reduce(
          (somme, preuve) => somme + preuve.nombres.filter((n) => n.etat === "absent").length,
          0,
        );

  if (absents > 0) {
    return `${pluriel(absents, "chiffre non vérifié", "chiffres non vérifiés")}`;
  }
  return "Chiffres non vérifiés";
}

function decrireCellule(cellule: CellulePreuve): string {
  const reperes = Object.entries(cellule.repere).map(
    ([colonne, valeur]) => `${colonne} = ${valeur}`,
  );
  const ligne =
    reperes.length > 0
      ? `ligne ${reperes.join(", ")} (n° ${cellule.ligne})`
      : `ligne ${cellule.ligne}`;
  return `${ligne}, colonne ${cellule.colonne}, analyse ${cellule.analyse}`;
}

function detailNombre(entree: NombrePreuve): string {
  if (entree.etat === "absent") return "";
  if (entree.etat === "exempte") return entree.raison ?? "";
  const cellules = entree.cellules ?? [];
  if (cellules.length === 0) return "";
  const texte = cellules.map(decrireCellule).join(" ; ");
  return entree.plusieurs ? `${texte} (et d'autres cellules)` : texte;
}

/**
 * Range les preuves d'une fiche (et ses constats de sens, spec 31) par diapositive
 * (`sections[i].diapositives[j]`), les autres textes sous `support`, dans l'ordre d'apparition.
 */
export function groupesDePreuves(
  preuves: PreuveTexte[],
  sens: ConstatSens[] = [],
): GroupePreuves[] {
  const groupes: GroupePreuves[] = [];
  const parCle = new Map<string, GroupePreuves>();
  const parChemin = new Map<string, TextePreuveGroupe>();

  function obtenirTexte(chemin: string): TextePreuveGroupe {
    const existant = parChemin.get(chemin);
    if (existant) return existant;

    const diapo = RE_DIAPOSITIVE.exec(chemin);
    const cle = diapo?.[1] ?? "support";
    const champ = diapo ? (chemin.split(".").at(-1) ?? diapo[2] ?? chemin) : chemin;

    let groupe = parCle.get(cle);
    if (!groupe) {
      groupe = { cle, textes: [] };
      parCle.set(cle, groupe);
      groupes.push(groupe);
    }
    const texte: TextePreuveGroupe = { chemin, champ, nombres: [], sens: [] };
    groupe.textes.push(texte);
    parChemin.set(chemin, texte);
    return texte;
  }

  for (const preuve of preuves) {
    if (preuve.nombres.length === 0) continue;
    const texte = obtenirTexte(preuve.chemin);
    texte.nombres.push(
      ...preuve.nombres.map((n) => ({
        nombre: n.nombre,
        etat: n.etat,
        detail: detailNombre(n),
        cellules: n.cellules ?? [],
        plusieurs: Boolean(n.plusieurs),
      })),
    );
  }

  for (const constat of sens) {
    const texte = obtenirTexte(constat.chemin);
    texte.sens.push(constat);
  }

  return groupes;
}

/**
 * Rattache chaque nombre `cite` à sa citation, jointe par `(chemin, nombre)` : « d'après <titre>,
 * passage <n> » (« (document périmé) » si besoin) et le lien vers le passage. Ne modifie ni les
 * autres lignes ni les groupes reçus.
 */
export function attacherCitations(
  groupes: GroupePreuves[],
  citations: CitationPreuve[],
  documents: DocumentProvenance[] = [],
): GroupePreuves[] {
  if (citations.length === 0) return groupes;
  const parCle = new Map(citations.map((c) => [`${c.chemin}\u0000${c.nombre}`, c]));
  const parDocument = new Map(documents.map((d) => [d.id, d]));

  return groupes.map((groupe) => ({
    ...groupe,
    textes: groupe.textes.map((texte) => ({
      ...texte,
      nombres: texte.nombres.map((ligne) => {
        if (ligne.etat !== "cite") return ligne;
        const citation = parCle.get(`${texte.chemin}\u0000${ligne.nombre}`);
        if (!citation) return ligne;
        const document = parDocument.get(citation.document);
        let detail = `d'après ${document?.titre ?? citation.document}, passage ${citation.passage}`;
        if (document?.perime) detail += " (document périmé)";
        if (document?.supprime) detail += " (document supprimé)";
        else if (citation.tient === false) detail += " (le document ne porte plus ce nombre)";
        return {
          ...ligne,
          detail,
          lienPassage: {
            rubrique: "connaissances" as const,
            document: citation.document,
            passage: citation.passage,
          },
          citationTient: citation.tient !== false && !document?.supprime,
        };
      }),
    })),
  }));
}

const NATURES_SENS: Record<NatureSens, string> = {
  direction: "Direction",
  superlatif: "Superlatif",
  pic: "Pic",
  cause: "Cause",
};

/** Libellé lisible d'une nature de constat de sens (spec 31). */
export function libelleNatureSens(nature: NatureSens): string {
  return NATURES_SENS[nature] ?? nature;
}

/** Intitulé lisible d'un groupe de preuves (`support` ou `sections[i].diapositives[j]`). */
export function libelleGroupePreuves(cle: string): string {
  if (cle === "support") return "Support";
  const match = RE_CLE_DIAPOSITIVE.exec(cle);
  if (match) return `Section ${Number(match[1]) + 1}, diapositive ${Number(match[2]) + 1}`;
  return cle;
}

const CHAMPS_LISIBLES: Record<string, string> = {
  titre: "Titre",
  sous_titre: "Sous-titre",
  commentaire: "Commentaire",
};

/** Intitulé lisible du champ d'un texte de preuve. */
export function libelleChampPreuve(champ: string): string {
  const connu = CHAMPS_LISIBLES[champ];
  if (connu) return connu;
  const element = RE_ELEMENT.exec(champ);
  if (element) {
    return `${element[1] === "points" ? "Point" : "Encadré"} ${Number(element[2]) + 1}`;
  }
  const conclusion = RE_CONCLUSION.exec(champ);
  if (conclusion) return `Conclusion ${Number(conclusion[1]) + 1}`;
  const section = RE_SECTION.exec(champ);
  if (section) {
    const fin = CHAMPS_LISIBLES[section[2] ?? ""] ?? section[2];
    return `Section ${Number(section[1]) + 1}, ${fin?.toLowerCase() ?? ""}`;
  }
  return champ;
}

/** Extrait l'en-tête et les cellules en texte d'un tableau (lignes en objets ou en listes). */
export function normaliserTableau(
  lignes: LigneTableau[],
  colonnes?: string[],
): { colonnes: string[]; lignes: string[][] } {
  if (lignes.length === 0) {
    return { colonnes: colonnes ?? [], lignes: [] };
  }

  const premiere = lignes[0];
  if (Array.isArray(premiere)) {
    const largeur = Math.max(
      colonnes?.length ?? 0,
      ...lignes.map((ligne) => (Array.isArray(ligne) ? ligne.length : 0)),
    );
    const entete =
      colonnes && colonnes.length >= largeur
        ? colonnes
        : Array.from({ length: largeur }, (_, i) => colonnes?.[i] ?? `Colonne ${i + 1}`);
    return {
      colonnes: entete,
      lignes: lignes.map((ligne) => {
        const valeurs = Array.isArray(ligne) ? ligne : [];
        return entete.map((_, i) => texteCellule(valeurs[i]));
      }),
    };
  }

  const entete: string[] = colonnes ? [...colonnes] : [];
  const vues = new Set(entete);
  for (const ligne of lignes) {
    if (!ligne || Array.isArray(ligne)) continue;
    for (const cle of Object.keys(ligne)) {
      if (!vues.has(cle)) {
        vues.add(cle);
        entete.push(cle);
      }
    }
  }

  return {
    colonnes: entete,
    lignes: lignes.map((ligne) => {
      const objet = ligne && !Array.isArray(ligne) ? ligne : {};
      return entete.map((colonne) => texteCellule(objet[colonne]));
    }),
  };
}

function texteCellule(valeur: unknown): string {
  if (valeur === null || valeur === undefined) return "";
  if (typeof valeur === "string") return valeur;
  if (typeof valeur === "number" || typeof valeur === "boolean") return String(valeur);
  return JSON.stringify(valeur);
}

function echapperCsv(cellule: string): string {
  if (!/[",\n\r]/.test(cellule)) return cellule;
  return `"${cellule.replace(/"/g, '""')}"`;
}

/** Sérialise un tableau d'analyse en CSV (RFC 4180, séparateur virgule). */
export function tableauEnCsv(lignes: LigneTableau[], colonnes?: string[]): string {
  const normalise = normaliserTableau(lignes, colonnes);
  if (normalise.colonnes.length === 0) return "";
  const lignesCsv = [
    normalise.colonnes.map(echapperCsv).join(","),
    ...normalise.lignes.map((ligne) => ligne.map(echapperCsv).join(",")),
  ];
  return lignesCsv.join("\n");
}
