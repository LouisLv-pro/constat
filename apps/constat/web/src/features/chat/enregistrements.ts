// Spec 92 : ce que l'agent enregistre dans le projet. Fonctions pures.
import type { Polarite } from "@/lib/projets";

export type ObjetEnregistre = "note" | "evenement" | "terme" | "metrique" | "source";

/** Une entrée de la clé d'état `enregistrements`, par id d'appel. */
export interface Enregistrement {
  objet: ObjetEnregistre;
  /** `refus` : jugé par le code avant toute carte, rien n'est écrit. */
  nature: "ajout" | "modification" | "refus";
  /** L'appel passe par la carte de validation. */
  carte: boolean;
  avant: Record<string, unknown> | null;
  apres: Record<string, unknown> | null;
  cle: string;
  empreinte: string;
  libelle: string;
  etat: "prevu" | "fait" | "refuse";
  /** Spec 114 : l'élément proche reconnu par Jev (sa clé), et celui que l'ajout remplace. */
  proche?: string;
  relation?: "meme" | "contredit";
  remplace?: string;
}

/** La rubrique des Paramètres où l'élément est rangé. */
export const RUBRIQUES: Record<ObjetEnregistre, string> = {
  note: "Mémoire",
  evenement: "Contexte métier",
  terme: "Glossaire",
  metrique: "Métrique",
  source: "Source",
};

export function rubriqueDe(objet: unknown): string {
  return Object.hasOwn(RUBRIQUES, String(objet))
    ? RUBRIQUES[objet as ObjetEnregistre]
    : "Enregistrement";
}

export function intituleEnregistrement(entree: { objet: unknown; libelle: string }): string {
  const rubrique = rubriqueDe(entree.objet);
  return entree.libelle ? `${rubrique} : ${entree.libelle}` : rubrique;
}

/** « Annuler » : seulement pour un ajout écrit sans carte (les métriques et sources en ont une). */
export function annulable(entree: Enregistrement): boolean {
  return (
    entree.etat === "fait" &&
    entree.nature === "ajout" &&
    !entree.carte &&
    ["note", "evenement", "terme"].includes(entree.objet)
  );
}

export interface Champ {
  libelle: string;
  /** Ancienne valeur d'un champ qui change ; null quand il n'y a rien à comparer. */
  avant: string | null;
  apres: string;
  /** SQL : police à chasse fixe. */
  code: boolean;
}

const LIBELLES: Record<string, string> = {
  note: "Note",
  debut: "Début",
  fin: "Fin",
  titre: "Titre",
  description: "Description",
  terme: "Terme",
  definition: "Définition",
  formule: "Formule",
  synonymes: "Synonymes",
  colonnes: "Colonnes",
  id: "Identifiant",
  libelle: "Libellé",
  table: "Table",
  expression: "Expression",
  filtre: "Filtre",
  unite: "Unité",
  polarite: "Polarité",
  grain: "Grain",
};
/** Les mots des Paramètres (rubriques Métriques et Données). */
const POLARITES: Record<Polarite, string> = {
  HIGHER_IS_BETTER: "hausse bonne",
  LOWER_IS_BETTER: "hausse mauvaise",
  TARGET_BASED: "cible",
  NEUTRAL_CATEGORICAL: "neutre",
};
const CODE = new Set(["expression", "filtre", "formule"]);
// Montrés même inchangés : ils disent de quel élément on parle, et ce qu'une métrique calcule.
const TOUJOURS = new Set(["terme", "id", "table", "expression"]);

type Objet = Record<string, unknown>;

function estObjet(valeur: unknown): valeur is Objet {
  return typeof valeur === "object" && valeur !== null && !Array.isArray(valeur);
}

/** Texte lisible d'une valeur, jamais du JSON. */
function texte(valeur: unknown): string {
  if (valeur === null || valeur === undefined) return "";
  if (Array.isArray(valeur)) return valeur.map(texte).filter(Boolean).join(", ");
  if (estObjet(valeur)) {
    return Object.entries(valeur)
      .map(([cle, v]) => [LIBELLES[cle] ?? cle, texte(v)])
      .filter(([, v]) => v)
      .map(([cle, v]) => `${cle} : ${v}`)
      .join(", ");
  }
  return String(valeur as string | number | boolean);
}

/** Texte d'un champ : la polarité est un code, montré par son libellé. */
function texteDuChamp(cle: string, valeur: unknown): string {
  const lu = texte(valeur);
  return cle === "polarite" && Object.hasOwn(POLARITES, lu) ? POLARITES[lu as Polarite] : lu;
}

/** Les colonnes d'une source, par nom. */
function colonnesDeSource(valeur: unknown): Map<string, Objet> {
  const liste = Array.isArray(valeur) ? valeur.filter(estObjet) : [];
  return new Map(liste.map((colonne) => [texte(colonne.nom), colonne]));
}

/** Les champs que la carte montre : ceux de `apres`, avec l'ancienne valeur de ceux qui changent. */
export function champsLisibles(objet: unknown, avant: Objet | null, apres: Objet | null): Champ[] {
  const champs: Champ[] = [];
  const ajouter = (cle: string, ancien: unknown, nouveau: unknown, prefixe = "") => {
    const [a, n] = [texteDuChamp(cle, ancien), texteDuChamp(cle, nouveau)];
    const change = avant !== null && a !== n;
    // Une modification ne montre que ce qui change, et ce qui identifie l'élément.
    if (avant !== null && !change && !TOUJOURS.has(cle)) return;
    if (!n && !(change && a)) return;
    const libelle = LIBELLES[cle] ?? cle;
    champs.push({
      libelle: prefixe ? `${prefixe}, ${libelle.toLowerCase()}` : libelle,
      avant: change && a ? a : null,
      apres: n || "(vide)",
      code: CODE.has(cle),
    });
  };

  for (const [cle, valeur] of Object.entries(apres ?? {})) {
    if (objet === "source" && cle === "colonnes") {
      const anciennes = colonnesDeSource(avant?.colonnes);
      for (const [nom, colonne] of colonnesDeSource(valeur)) {
        for (const [sous, v] of Object.entries(colonne)) {
          if (sous !== "nom") ajouter(sous, anciennes.get(nom)?.[sous], v, `Colonne ${nom}`);
        }
      }
    } else {
      ajouter(cle, avant?.[cle], valeur);
    }
  }
  return champs;
}
