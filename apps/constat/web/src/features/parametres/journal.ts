// Spec 32 : logique pure de la rubrique « Journal » des Paramètres (compteurs, derniers événements
// et éligibilité à « En faire un cas témoin »).

export const PHRASE_CONFIDENTIALITE = "Ce journal reste sur ce poste.";

export interface EvenementJournal {
  quand: string;
  type: string;
  fil: string | null;
  details: Record<string, unknown>;
}

export interface CompteursJournal {
  requetes: number;
  refus_requetes: number;
  part_refus_requetes: number;
  supports: number;
  part_refus_premier_essai: Record<string, number>;
  textes_reecrits: number;
  textes_reecrits_par_support: number;
  part_supports_certifies: number;
  avis_hauts: number;
  avis_bas: number;
}

export interface LectureJournal {
  trente_jours: CompteursJournal;
  depuis_le_debut: CompteursJournal;
  derniers: EvenementJournal[];
}

export interface LigneCompteur {
  libelle: string;
  valeur: string;
}

export type EvenementJournalAvecCas = EvenementJournal & { cas: boolean };

export interface ResumeJournal {
  phrase: string;
  trenteJours: LigneCompteur[];
  depuisLeDebut: LigneCompteur[];
  derniers: EvenementJournalAvecCas[];
}

function formaterEntier(valeur: number): string {
  if (!Number.isFinite(valeur)) return "0";
  return String(Math.round(valeur));
}

function formaterPart(fraction: number): string {
  if (!Number.isFinite(fraction)) return "0 %";
  return `${Math.round(fraction * 100)} %`;
}

function formaterDecimal(valeur: number): string {
  if (!Number.isFinite(valeur)) return "0";
  const arrondi = Math.round(valeur * 10) / 10;
  if (Number.isInteger(arrondi)) return String(arrondi);
  return arrondi.toFixed(1).replace(".", ",");
}

function lignesCompteurs(compteurs: CompteursJournal): LigneCompteur[] {
  const lignes: LigneCompteur[] = [
    { libelle: "Requêtes", valeur: formaterEntier(compteurs.requetes) },
    { libelle: "Refus de requêtes", valeur: formaterPart(compteurs.part_refus_requetes) },
    { libelle: "Supports publiés", valeur: formaterEntier(compteurs.supports) },
  ];

  for (const [motif, part] of Object.entries(compteurs.part_refus_premier_essai ?? {})) {
    lignes.push({
      libelle: `Refus au premier essai (${motif})`,
      valeur: formaterPart(part),
    });
  }

  lignes.push(
    {
      libelle: "Textes réécrits par support",
      valeur: formaterDecimal(compteurs.textes_reecrits_par_support),
    },
    {
      libelle: "Supports à requête certifiée",
      valeur: formaterPart(compteurs.part_supports_certifies),
    },
    { libelle: "Avis hauts", valeur: formaterEntier(compteurs.avis_hauts) },
    { libelle: "Avis bas", valeur: formaterEntier(compteurs.avis_bas) },
  );

  return lignes;
}

/**
 * Un événement peut devenir un cas témoin seulement s'il s'agit d'un refus de support, d'un texte
 * réécrit ou d'un avis bas (spec 32).
 */
export function peutEnFaireUnCas(evenement: EvenementJournal): boolean {
  if (evenement.type === "refus_support" || evenement.type === "texte_reecrit") return true;
  if (evenement.type === "avis") return evenement.details.avis === "bas";
  return false;
}

/** Met en forme les deux fenêtres de compteurs et annote chaque événement avec `cas`. */
export function resumeJournal(lecture: LectureJournal): ResumeJournal {
  return {
    phrase: PHRASE_CONFIDENTIALITE,
    trenteJours: lignesCompteurs(lecture.trente_jours),
    depuisLeDebut: lignesCompteurs(lecture.depuis_le_debut),
    derniers: lecture.derniers.map((evenement) => ({
      ...evenement,
      cas: peutEnFaireUnCas(evenement),
    })),
  };
}

const LIBELLES_TYPE: Record<string, string> = {
  requete: "Requête réussie",
  refus_requete: "Requête refusée",
  support: "Support publié",
  preuve_rattachee: "Preuve rattachée",
  refus_support: "Support refusé",
  texte_reecrit: "Texte réécrit",
  rejeu: "Rejeu",
  polarite_corrigee: "Polarité corrigée",
  contrat_corrige: "Contrat corrigé",
  note: "Note de mémoire",
  avis: "Avis",
  reponse: "Réponse contrôlée",
  jev: "Décision Jev",
};

/** Intitulé lisible d'un type d'événement du journal. */
export function libelleTypeEvenement(type: string): string {
  return LIBELLES_TYPE[type] ?? type;
}

function chaine(valeur: unknown): string | null {
  return typeof valeur === "string" && valeur.trim() !== "" ? valeur.trim() : null;
}

function nombre(valeur: unknown): number | null {
  return typeof valeur === "number" && Number.isFinite(valeur) ? valeur : null;
}

function listeChaines(valeur: unknown): string[] {
  if (!Array.isArray(valeur)) return [];
  return valeur.filter((v): v is string => typeof v === "string" && v.trim() !== "");
}

/** Résumé lisible des `details` d'un événement du journal (sans jamais afficher de JSON brut). */
export function resumeDetailsEvenement(evenement: EvenementJournal): string {
  const { type, details } = evenement;

  if (type === "requete") {
    const analyse = chaine(details.analyse);
    const avertissements = listeChaines(details.avertissements);
    const morceaux = [
      analyse ? `analyse ${analyse}` : null,
      avertissements.length > 0 ? `avertissements : ${avertissements.join(", ")}` : null,
    ].filter(Boolean);
    return morceaux.join(" · ");
  }

  if (type === "refus_requete") {
    const motif = chaine(details.motif);
    return motif ? `motif : ${motif}` : "";
  }

  if (type === "support") {
    const support = chaine(details.support);
    const version = nombre(details.version);
    const confiance = chaine(details.confiance);
    const certifiees = nombre(details.certifiees);
    const morceaux = [
      support ? `${support}${version ? ` v${version}` : ""}` : null,
      confiance ? `confiance : ${confiance}` : null,
      certifiees && certifiees > 0
        ? `${certifiees} ${certifiees === 1 ? "requête certifiée" : "requêtes certifiées"}`
        : null,
    ].filter(Boolean);
    return morceaux.join(" · ");
  }

  // Spec 101 : combien de textes sont prouvés par une analyse que leur diapositive ne montre pas.
  if (type === "preuve_rattachee") {
    const support = chaine(details.support);
    const version = nombre(details.version);
    const textes = nombre(details.nombre);
    return [
      support ? `${support}${version ? ` v${version}` : ""}` : null,
      textes ? `${textes} ${textes === 1 ? "texte" : "textes"}` : null,
    ]
      .filter(Boolean)
      .join(" · ");
  }

  if (type === "refus_support") {
    const motif = chaine(details.motif);
    const regles = listeChaines(details.regles);
    const morceaux = [
      motif ? `motif : ${motif}` : null,
      regles.length > 0 ? `règles : ${regles.join(", ")}` : null,
    ].filter(Boolean);
    return morceaux.join(" · ");
  }

  if (type === "texte_reecrit") {
    const support = chaine(details.support);
    const version = nombre(details.version);
    const chemins = listeChaines(details.chemins);
    const morceaux = [
      support ? `${support}${version ? ` v${version}` : ""}` : null,
      chemins.length > 0 ? chemins.join(", ") : null,
    ].filter(Boolean);
    return morceaux.join(" · ");
  }

  if (type === "rejeu") {
    const automatisation = chaine(details.automatisation);
    const etat = chaine(details.etat);
    return [automatisation, etat].filter(Boolean).join(" · ");
  }

  if (type === "polarite_corrigee") {
    const table = chaine(details.table);
    const colonne = chaine(details.colonne);
    return table && colonne ? `${table}.${colonne}` : (table ?? colonne ?? "");
  }

  if (type === "contrat_corrige") {
    const table = chaine(details.table);
    const champs = listeChaines(details.champs);
    return [table, champs.length > 0 ? champs.join(", ") : null].filter(Boolean).join(" · ");
  }

  if (type === "note") {
    const decision = chaine(details.decision);
    if (decision === "approuvee") return "approuvée";
    if (decision === "refusee") return "refusée";
    return decision ?? "";
  }

  if (type === "avis") {
    const avis = chaine(details.avis);
    const cible = chaine(details.cible);
    const support = chaine(details.support);
    const version = nombre(details.version);
    const motif = chaine(details.motif);
    const lieu =
      cible === "support" && support
        ? `support ${support}${version ? ` v${version}` : ""}`
        : cible === "reponse"
          ? "réponse"
          : cible;
    return [
      avis === "haut" ? "pouce haut" : avis === "bas" ? "pouce bas" : avis,
      lieu,
      motif ? `« ${motif} »` : null,
    ]
      .filter(Boolean)
      .join(" · ");
  }

  if (type === "jev") {
    const decision = chaine(details.decision);
    const cible = chaine(details.cible);
    const reponse = details.reponse !== undefined ? String(details.reponse) : null;
    return [decision, cible, reponse ? `→ ${reponse}` : null].filter(Boolean).join(" · ");
  }

  const paires = Object.entries(details)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k} : ${Array.isArray(v) ? v.join(", ") : String(v)}`);
  return paires.join(" · ");
}
