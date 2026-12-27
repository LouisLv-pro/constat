// Spec 48 : logique pure de la rubrique Données en maître-détail (pastilles, filtre des colonnes
// et modèle d'enregistrement unique où la polarité attend « Enregistrer »).
import type { ColonneContrat, ColonneProfil, Contrat, Polarite, Profil } from "@/lib/projets";
import { champsModifies } from "./donnees";

export type PastilleColonne = "a_confirmer" | "sensible" | "a_documenter" | "alerte";
export type FiltreColonnes = "tout" | "a_confirmer" | "a_documenter" | "sensibles";

export interface BrouillonSource {
  contrat: Contrat;
  polarites: Record<string, Polarite | null>;
}

export interface ChangementPolarite {
  colonne: string;
  polarite: Polarite;
}

export interface ActionsEnregistrementSource {
  definirContrat: (contrat: Contrat) => Promise<unknown>;
  definirPolarite: (colonne: string, polarite: Polarite) => Promise<unknown>;
}

/** Pastilles portées par une colonne dans la liste maître de la rubrique Données. */
export function pastillesColonne(
  colonne: ColonneContrat,
  profil?: ColonneProfil,
): PastilleColonne[] {
  const pastilles: PastilleColonne[] = [];
  if (Object.values(colonne.origines ?? {}).some((origine) => origine !== "utilisateur")) {
    pastilles.push("a_confirmer");
  }
  if (colonne.sensible === true) {
    pastilles.push("sensible");
  }
  if (colonne.libelle.trim() === "" || colonne.description.trim() === "") {
    pastilles.push("a_documenter");
  }
  if ((profil?.alertes?.length ?? 0) > 0) {
    pastilles.push("alerte");
  }
  return pastilles;
}

const PASTILLE_DU_FILTRE: Record<Exclude<FiltreColonnes, "tout">, PastilleColonne> = {
  a_confirmer: "a_confirmer",
  a_documenter: "a_documenter",
  sensibles: "sensible",
};

/** Filtre les colonnes selon le filtre choisi, dans l'ordre initial de la source. */
export function filtrerColonnes(
  colonnes: readonly ColonneContrat[],
  profils: readonly ColonneProfil[],
  filtre: FiltreColonnes,
): ColonneContrat[] {
  if (filtre === "tout") return [...colonnes];
  const profilParNom = new Map(profils.map((p) => [p.nom, p]));
  const attendue = PASTILLE_DU_FILTRE[filtre];
  return colonnes.filter((colonne) =>
    pastillesColonne(colonne, profilParNom.get(colonne.nom)).includes(attendue),
  );
}

/** Crée le brouillon unifié d'une source : contrat + polarités des colonnes numériques. */
export function creerBrouillonSource(contrat: Contrat, profil: Profil): BrouillonSource {
  const polarites: Record<string, Polarite | null> = {};
  for (const colonne of profil.colonnes) {
    if (colonne.type === "nombre") {
      polarites[colonne.nom] = colonne.polarite ?? null;
    }
  }
  return {
    contrat: structuredClone(contrat),
    polarites,
  };
}

/** Modifie la polarité d'une colonne dans le brouillon, sans muter l'entrée ni appeler le serveur. */
export function modifierPolariteBrouillon(
  brouillon: BrouillonSource,
  colonne: string,
  polarite: Polarite,
): BrouillonSource {
  return {
    ...brouillon,
    polarites: {
      ...brouillon.polarites,
      [colonne]: polarite,
    },
  };
}

/** Colonnes dont la polarité diffère de l'état initial (et vaut une polarité choisie). */
export function polaritesModifiees(
  initial: BrouillonSource,
  brouillon: BrouillonSource,
): ChangementPolarite[] {
  const changements: ChangementPolarite[] = [];
  for (const [colonne, polarite] of Object.entries(brouillon.polarites)) {
    if (polarite !== null && polarite !== initial.polarites[colonne]) {
      changements.push({ colonne, polarite });
    }
  }
  return changements;
}

/** Vrai si au moins un champ du contrat ou une polarité diffère de l'état initial. */
export function estModifieSource(initial: BrouillonSource, brouillon: BrouillonSource): boolean {
  return (
    champsModifies(initial.contrat, brouillon.contrat).length > 0 ||
    polaritesModifiees(initial, brouillon).length > 0
  );
}

/** Enregistre uniquement ce qui a changé : contrat et/ou polarités modifiées. */
export async function enregistrerBrouillonSource(
  initial: BrouillonSource,
  brouillon: BrouillonSource,
  actions: ActionsEnregistrementSource,
): Promise<void> {
  if (champsModifies(initial.contrat, brouillon.contrat).length > 0) {
    await actions.definirContrat(brouillon.contrat);
  }
  for (const { colonne, polarite } of polaritesModifiees(initial, brouillon)) {
    await actions.definirPolarite(colonne, polarite);
  }
}
