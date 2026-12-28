// Spec 09, « Étapes d'outils » : repli des étapes d'un tour fini, motif d'un refus, avertissements
// classés (spec 74), boutons d'une étape. Fonctions pures.

import type { ClasseAvertissement } from "@/features/support/preuves";

/** Spec 112 : l'outil qui crée ou modifie un tableau de bord. */
export const OUTIL_TABLEAU = "composer_tableau_de_bord";

/** Les outils qui mettent une analyse sous les yeux de l'agent, et l'argument qui la nomme (spec 115). */
const ARGUMENT_ANALYSE: Record<string, string> = { interroger: "id", relire: "analyse" };

/** Une requête ou une relecture : l'étape porte une analyse, ses avertissements et son résultat. */
export const litUneAnalyse = (nom: string): boolean => Object.hasOwn(ARGUMENT_ANALYSE, nom);

/** L'id de l'analyse d'une étape ; `undefined` pour un autre outil ou un appel encore incomplet. */
export function analyseDeAppel(appel: { name: string; args?: unknown }): string | undefined {
  if (!litUneAnalyse(appel.name)) return undefined;
  const args = appel.args as Record<string, unknown> | null | undefined;
  const id = args?.[ARGUMENT_ANALYSE[appel.name] ?? ""];
  return typeof id === "string" && id.trim() ? id.trim() : undefined;
}

export type EtatEtape = "en-cours" | "reussi" | "refuse";

export type { ClasseAvertissement };

/** Un avertissement d'`interroger`, tel que l'agent le pose dans `artifact.avertissements`. */
export interface AvertissementClasse {
  code: string;
  classe: ClasseAvertissement;
  /** Phrase pour l'utilisateur, sans code interne. */
  phrase: string;
  /** Texte de la méta ; absent d'un aperçu verrouillé par le masquage. */
  detail?: string;
}

/** Une réserve : un avertissement démontré par le code. */
export const estReserve = (a: { classe: string }): boolean => a.classe === "demontre";
/** Un éclairage : une information neutre. */
export const estEclairage = (a: { classe: string }): boolean => a.classe === "contexte";

export interface EtapeLue {
  id: string;
  nom: string;
  etat: EtatEtape;
  /** Texte de refus renvoyé par l'outil. */
  motif?: string | null;
  /** Avertissements classés d'une requête (`artifact` du message d'outil). */
  avertissements?: AvertissementClasse[];
  /** Spec 92 : ajout écrit sans carte, qui porte « Annuler ». */
  direct?: boolean;
}

export type ElementEtapes =
  { type: "etape"; etape: EtapeLue } | { type: "resume"; libelle: string; etapes: EtapeLue[] };

export type AffichageEtapes = "resumer" | "tout";

function pluriel(nombre: number, singulier: string, plurielTexte: string): string {
  return `${nombre} ${nombre === 1 ? singulier : plurielTexte}`;
}

/** Résumé écrit par le code : « 4 requêtes, 1 support composé ». Pas de compte à zéro. */
function libelleResume(etapes: EtapeLue[]): string {
  const requetes = etapes.filter((e) => e.nom === "interroger").length;
  const relues = etapes.filter((e) => e.nom === "relire").length;
  const supports = etapes.filter((e) => e.nom === "composer_support").length;
  // Seulement ceux dont la carte manque : les autres ne sont plus des étapes (spec 109).
  const affichages = etapes.filter((e) => e.nom === "afficher").length;
  const tableaux = etapes.filter((e) => e.nom === OUTIL_TABLEAU).length;
  const notes = etapes.filter((e) => e.nom === "memoriser").length;
  const ajouts = etapes.filter((e) => e.nom === "enregistrer").length;
  const autres =
    etapes.length - requetes - relues - supports - affichages - tableaux - notes - ajouts;
  const parties = [
    relues > 0 ? pluriel(relues, "analyse relue", "analyses relues") : "",
    requetes > 0 ? pluriel(requetes, "requête", "requêtes") : "",
    affichages > 0 ? pluriel(affichages, "affichage", "affichages") : "",
    supports > 0 ? pluriel(supports, "support composé", "supports composés") : "",
    tableaux > 0 ? pluriel(tableaux, "tableau de bord", "tableaux de bord") : "",
    notes > 0 ? pluriel(notes, "note retenue", "notes retenues") : "",
    ajouts > 0 ? pluriel(ajouts, "enregistrement", "enregistrements") : "",
    autres > 0 ? pluriel(autres, "autre étape", "autres étapes") : "",
  ];
  return parties.filter(Boolean).join(", ");
}

/**
 * Refus que l'agent a corrigés seul : le même outil réussit plus loin dans le tour. `parLeCode` :
 * le refus vient du code ; celui de l'utilisateur, sur une carte, n'est pas une erreur corrigée.
 */
export function refusCorriges(
  etapes: readonly Pick<EtapeLue, "id" | "nom" | "etat">[],
  parLeCode: (id: string) => boolean,
): Set<string> {
  const reussis = new Set<string>();
  const corriges = new Set<string>();
  for (const etape of [...etapes].reverse()) {
    if (etape.etat === "reussi") reussis.add(etape.nom);
    // Spec 115 : une analyse prise pour une table par `interroger` se lit ensuite avec `relire`.
    const repris = reussis.has(etape.nom) || (etape.nom === "interroger" && reussis.has("relire"));
    if (etape.etat === "refuse" && repris && parLeCode(etape.id)) {
      corriges.add(etape.id);
    }
  }
  return corriges;
}

function repliable(etape: EtapeLue): boolean {
  return etape.etat === "reussi" && !etape.direct && !(etape.avertissements ?? []).some(estReserve);
}

/**
 * Tour fini : les étapes réussies consécutives et sans réserve se replient sous un résumé ;
 * un refus, une étape en cours, une réserve ou un ajout direct reste visible (une hypothèse ou un éclairage
 * n'empêche pas le repli). Une étape seule n'est pas
 * repliée (un résumé « 1 requête » ne cache rien de plus qu'elle).
 */
export function organiserEtapes(
  etapes: EtapeLue[],
  options: { tourFini: boolean; affichage: AffichageEtapes },
): ElementEtapes[] {
  if (!options.tourFini || options.affichage === "tout") {
    return etapes.map((etape) => ({ type: "etape", etape }));
  }
  const sortie: ElementEtapes[] = [];
  let groupe: EtapeLue[] = [];
  const clore = () => {
    if (groupe.length === 1 && groupe[0]) sortie.push({ type: "etape", etape: groupe[0] });
    else if (groupe.length > 1) {
      sortie.push({ type: "resume", libelle: libelleResume(groupe), etapes: groupe });
    }
    groupe = [];
  };
  for (const etape of etapes) {
    if (repliable(etape)) groupe.push(etape);
    else {
      clore();
      sortie.push({ type: "etape", etape });
    }
  }
  clore();
  return sortie;
}

/** Texte d'une sortie d'outil : une chaîne, ou un message dont `content` est une chaîne ou des blocs. */
function texteDeSortie(sortie: unknown): string {
  if (typeof sortie === "string") return sortie;
  if (typeof sortie !== "object" || sortie === null || !("content" in sortie)) return "";
  const { content } = sortie;
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((bloc: unknown) =>
      typeof bloc === "object" && bloc !== null && "text" in bloc && typeof bloc.text === "string"
        ? bloc.text
        : "",
    )
    .join("");
}

// Appel rejeté avant l'outil (LangGraph) : le texte recopie tous les arguments avant l'erreur.
const RE_APPEL_MAL_FORME =
  /^Error invoking tool '[^']*' with kwargs [\s\S]* with error:\s*([\s\S]*?)\s*Please fix the error and try again\.$/;

// Refus sur une carte : la bibliothèque écrit sa phrase devant la raison, et la suivante à la place
// d'une raison absente (fils d'avant la raison en français).
const RE_REFUS_DE_LA_CARTE =
  /^User rejected the tool call for `[^`]*` with (?:reason: ([\s\S]+)|id [\s\S]*)$/;

/** Le texte que l'outil a renvoyé pour un refus, ou `null` quand il n'y a rien à montrer. */
export function motifDeRefus(sortie: unknown): string | null {
  const texte = texteDeSortie(sortie).trim();
  const detail = RE_APPEL_MAL_FORME.exec(texte)?.[1];
  if (detail) return `Appel mal formé : ${detail}`;
  const refus = RE_REFUS_DE_LA_CARTE.exec(texte);
  if (refus) return refus[1] ?? "Refusé par l'utilisateur.";
  return texte === "" ? null : texte;
}

/** Message d'outil du fil (type `Message` du SDK), réduit à ce que lit l'interface. */
export interface MessageOutil {
  tool_call_id?: string;
  artifact?: unknown;
}

/**
 * Les messages d'outil du fil par id d'appel, avec leurs avertissements classés. Le flux du SDK
 * reconstruit un message d'outil sans `artifact` : la clé d'état `avertissements_outils`
 * (`stream.values`) fait foi, `artifact` sert de repli (fil rechargé).
 */
export function messagesOutilDuFil(
  messages: readonly { type?: string; tool_call_id?: string; artifact?: unknown }[],
  parAppel: Readonly<Record<string, unknown>> | null | undefined,
): Map<string, MessageOutil> {
  const sortie = new Map<string, MessageOutil>();
  for (const message of messages) {
    if (message.type === "tool" && typeof message.tool_call_id === "string") {
      sortie.set(message.tool_call_id, {
        tool_call_id: message.tool_call_id,
        artifact: message.artifact,
      });
    }
  }
  for (const [id, avertissements] of Object.entries(parAppel ?? {})) {
    sortie.set(id, { tool_call_id: id, artifact: { avertissements } });
  }
  return sortie;
}

function estEntree(valeur: unknown): valeur is AvertissementClasse {
  if (typeof valeur !== "object" || valeur === null) return false;
  const v = valeur as Record<string, unknown>;
  return typeof v.code === "string" && typeof v.classe === "string" && typeof v.phrase === "string";
}

/** Les avertissements classés de `artifact` ; `[]` sans `artifact` (fil d'avant la spec 74). */
export function avertissementsDeArtefact(artefact: unknown): AvertissementClasse[] {
  if (typeof artefact !== "object" || artefact === null) return [];
  const liste = (artefact as { avertissements?: unknown }).avertissements;
  return Array.isArray(liste) ? liste.filter(estEntree) : [];
}

/** Forme minimale d'un appel d'outil assemblé par `useStream` (`AssembledToolCall`). */
export interface AppelOutil {
  callId: string;
  name: string;
  status: string;
  output: unknown;
  error?: string;
}

/**
 * Étape lisible d'un appel d'outil : état, motif d'un refus, avertissements d'une requête.
 * `message` : le message d'outil du fil, dont `artifact` porte les avertissements classés.
 */
export function etapeDeAppel(appel: AppelOutil, message?: MessageOutil | null): EtapeLue {
  const sortie = appel.output as { status?: unknown } | null;
  let etat: EtatEtape = "reussi";
  if (appel.status === "running") etat = "en-cours";
  // Un outil qui échoue peut aussi rendre un ToolMessage marqué `status: "error"`.
  else if (
    appel.status === "error" ||
    (typeof sortie === "object" && sortie !== null && sortie.status === "error")
  ) {
    etat = "refuse";
  }
  return {
    id: appel.callId,
    nom: appel.name,
    etat,
    motif: etat === "refuse" ? (motifDeRefus(appel.output) ?? motifDeRefus(appel.error)) : null,
    avertissements: litUneAnalyse(appel.name) ? avertissementsDeArtefact(message?.artifact) : [],
  };
}

export function actionsEtape(etape: { nom: string; etat: string; sql?: string }): {
  ouvrir: boolean;
  copierSql: boolean;
  voirResultat: boolean;
} {
  const reussi = etape.etat === "reussi";
  return {
    ouvrir: (etape.nom === "composer_support" || etape.nom === OUTIL_TABLEAU) && reussi,
    copierSql: etape.nom === "interroger" && Boolean(etape.sql),
    voirResultat: litUneAnalyse(etape.nom) && reussi,
  };
}
