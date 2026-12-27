// Spec 26 : logique pure de la rubrique « Métriques » des Paramètres.

import type { Metrique, ResultatTest } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";

/** La raison d'une métrique `cassee` ; `null` pour une métrique valide (même avec une raison périmée). */
export function raisonDeLaMetrique(metrique: {
  etat?: "valide" | "cassee";
  raison?: string;
}): string | null {
  return metrique.etat === "cassee" ? metrique.raison || "Raison inconnue." : null;
}

export interface EtatFiche {
  ouverte: boolean;
  erreur: string | null;
  enCours: boolean;
}

export interface Fiche<M> {
  brouillon: () => M;
  modifier: (champ: keyof M, valeur: string) => void;
  /** Ne lève jamais : un refus reste affiché dans la fiche, qui garde la saisie. */
  soumettre: () => Promise<void>;
  etat: () => EtatFiche;
}

/**
 * Fiche d'une métrique. Un refus de `enregistrer` garde la fiche ouverte avec sa saisie et son
 * message ; un succès la ferme. Une soumission en cours bloque la suivante (double clic).
 */
export function creerFiche<M extends object>(
  initiale: M,
  enregistrer: (brouillon: M) => Promise<unknown>,
): Fiche<M> {
  let brouillon: M = { ...initiale };
  let ouverte = true;
  let erreur: string | null = null;
  let enCours = false;
  return {
    brouillon: () => brouillon,
    modifier(champ, valeur) {
      brouillon = { ...brouillon, [champ]: valeur };
    },
    async soumettre() {
      if (enCours) return;
      enCours = true;
      try {
        await enregistrer(brouillon);
        ouverte = false;
        erreur = null;
      } catch (e) {
        erreur = messageErreur(e) || "Enregistrement refusé.";
      } finally {
        enCours = false;
      }
    },
    etat: () => ({ ouverte, erreur, enCours }),
  };
}

/** Texte de la valeur rendue par « Tester » ; `null` : l'agrégat est NULL. */
export function texteValeur(resultat: ResultatTest): string {
  return resultat.valeur === null
    ? "Aucune valeur (aucune ligne ne correspond)"
    : resultat.valeur.toLocaleString("fr-FR");
}

/** Champs saisis en texte : les synonymes se séparent par une virgule. */
export interface BrouillonMetrique {
  id: string;
  libelle: string;
  description: string;
  table: string;
  expression: string;
  filtre: string;
  unite: string;
  polarite: string;
  synonymes: string;
}

export function enBrouillon(m: Metrique | null, table: string): BrouillonMetrique {
  return {
    id: m?.id ?? "",
    libelle: m?.libelle ?? "",
    description: m?.description ?? "",
    table: m?.table ?? table,
    expression: m?.expression ?? "",
    filtre: m?.filtre ?? "",
    unite: m?.unite ?? "",
    polarite: m?.polarite ?? "HIGHER_IS_BETTER",
    synonymes: (m?.synonymes ?? []).join(", "),
  };
}

/** Métrique à envoyer : les champs calculés (`etat`, `raison`, `additivite`) ne partent pas. */
export function enMetrique(b: BrouillonMetrique): Metrique {
  return {
    id: b.id.trim(),
    libelle: b.libelle.trim(),
    description: b.description.trim(),
    table: b.table,
    expression: b.expression.trim(),
    filtre: b.filtre.trim(),
    unite: b.unite.trim(),
    polarite: b.polarite as Metrique["polarite"],
    synonymes: b.synonymes
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
  };
}
