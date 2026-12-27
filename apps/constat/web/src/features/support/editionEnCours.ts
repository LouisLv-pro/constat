// Spec 89 : l'édition en cours, une liste de changements publiée en une seule version. Module pur :
// aucune fonction ne modifie la liste reçue (état React). Le web n'a aucune règle de composition
// ni de gabarit : il compose des changements, Python dit s'ils sont possibles.

import type { Changement } from "@/lib/projets";
import { libelleChamp } from "./edition";
import { libelleComposition } from "./compositions";

const LIBELLES_GABARIT: Record<string, string> = {
  synthese: "Synthèse",
  chiffre_heros: "Chiffre héros",
  preuve: "Preuve",
  comparaison: "Comparaison",
  recommandation: "Recommandation",
};

/** Libellé français d'un gabarit ; un gabarit inconnu est rendu tel quel. */
export function libelleGabarit(gabarit: string): string {
  return LIBELLES_GABARIT[gabarit] ?? gabarit;
}

/**
 * Ajoute un changement à la fin. Un texte sur le même chemin que le dernier changement le
 * remplace : corriger deux fois de suite le même texte reste un seul geste à annuler.
 */
export function ajouterChangement(
  liste: readonly Changement[],
  changement: Changement,
): Changement[] {
  const dernier = liste.at(-1);
  if (
    changement.type === "texte" &&
    dernier?.type === "texte" &&
    dernier.chemin === changement.chemin
  ) {
    return [...liste.slice(0, -1), changement];
  }
  return [...liste, changement];
}

/**
 * L'aperçu à dessiner sous les contrats `contrats` (signature des contrats du projet), ou null.
 * Un aperçu calculé sous d'autres contrats (une colonne marquée sensible depuis) peut montrer des
 * valeurs que le support relu masque : il n'est jamais rendu, même arrivé après le changement.
 */
export function apercuSousContrats<T>(
  apercu: { valeur: T; contrats: string } | null,
  contrats: string,
): T | null {
  return apercu !== null && apercu.contrats === contrats ? apercu.valeur : null;
}

/** Retire le dernier changement ; une édition vide reste vide. */
export function retourArriere(liste: readonly Changement[]): Changement[] {
  return liste.slice(0, -1);
}

/** Clic sur une barre ou une part : la met en avant, ou l'enlève si elle l'est déjà. */
export function changementMiseEnAvant(
  cheminGraphique: string,
  categorie: string,
  miseEnAvantActuelle: string | null,
): Changement {
  return {
    type: "mise_en_avant",
    chemin: cheminGraphique,
    modalite: categorie === miseEnAvantActuelle ? null : categorie,
  };
}

const RE_DIAPOSITIVE = /^sections\[(\d+)\]\.diapositives\[(\d+)\]$/;
const RE_GRAPHIQUE = /^(sections\[\d+\]\.diapositives\[\d+\])\.graphiques\[(\d+)\]$/;
const RE_SECTION = /^sections\[(\d+)\]$/;

/** `[section, rang]` d'un chemin de diapositive de la demande, ou `null`. */
function position(chemin: string): [number, number] | null {
  const trouve = RE_DIAPOSITIVE.exec(chemin);
  return trouve ? [Number(trouve[1]), Number(trouve[2])] : null;
}

/** « diapositive 2 », ou « section 2, diapositive 3 » hors de la première section. */
function nomDiapositive(chemin: string): string {
  const p = position(chemin);
  if (!p) {
    const section = RE_SECTION.exec(chemin);
    return section ? `la fin de la section ${Number(section[1]) + 1}` : chemin;
  }
  const [s, j] = p;
  return s === 0 ? `diapositive ${j + 1}` : `section ${s + 1}, diapositive ${j + 1}`;
}

function nomGraphique(chemin: string): string {
  const trouve = RE_GRAPHIQUE.exec(chemin);
  if (!trouve) return chemin;
  return `graphique ${Number(trouve[2]) + 1} de la ${nomDiapositive(trouve[1] ?? "")}`;
}

function majuscule(texte: string): string {
  return texte.charAt(0).toLocaleUpperCase("fr") + texte.slice(1);
}

/** Une phrase courte qui dit ce que fait un changement, pour l'historique de l'édition. */
export function libelleChangement(changement: Changement): string {
  switch (changement.type) {
    case "texte":
      return `Texte modifié : ${libelleChamp(changement.chemin)}`;
    case "gabarit":
      return `${majuscule(nomDiapositive(changement.chemin))} en ${libelleGabarit(changement.gabarit)}`;
    case "composition":
      return `${majuscule(nomGraphique(changement.chemin))} en ${libelleComposition(changement.composition)}`;
    case "mesure":
      return `${majuscule(nomGraphique(changement.chemin))} montre « ${changement.mesure} »`;
    case "mise_en_avant":
      return changement.modalite === null
        ? `Mise en avant retirée du ${nomGraphique(changement.chemin)}`
        : `« ${changement.modalite} » mise en avant dans le ${nomGraphique(changement.chemin)}`;
    case "ordre":
      return RE_SECTION.test(changement.vers)
        ? `${majuscule(nomDiapositive(changement.chemin))} déplacée à ${nomDiapositive(changement.vers)}`
        : `${majuscule(nomDiapositive(changement.chemin))} déplacée avant la ${nomDiapositive(changement.vers)}`;
    case "supprimer":
      return `${majuscule(nomDiapositive(changement.chemin))} supprimée`;
    case "annexe":
      return changement.valeur
        ? `${majuscule(nomDiapositive(changement.chemin))} passée en annexe`
        : `${majuscule(nomDiapositive(changement.chemin))} sortie des annexes`;
    case "cle":
      return changement.valeur
        ? `${majuscule(nomDiapositive(changement.chemin))} marquée comme clé`
        : `${majuscule(nomDiapositive(changement.chemin))} n'est plus clé`;
    case "ajouter":
      return `Diapositive ajoutée depuis l'analyse « ${changement.analyse} »`;
  }
}

/** Chemins de diapositives de la demande, sans doublon, dans l'ordre de la demande. */
function ordonnes(chemins: readonly string[]): [string, number, number][] {
  const vus = new Map<string, [number, number]>();
  for (const chemin of chemins) {
    const p = position(chemin);
    if (p && !vus.has(chemin)) vus.set(chemin, p);
  }
  return [...vus]
    .map(([c, [s, j]]) => [c, s, j] as [string, number, number])
    .sort((a, b) => a[1] - b[1] || a[2] - b[2]);
}

/**
 * `vers` d'un changement `ordre` qui avance (`-1`) ou recule (`1`) une diapositive d'un cran
 * parmi les diapositives de contenu `chemins` (celles de `possibles.diapositives`). Avancer :
 * passer avant la précédente ; reculer : passer avant celle d'après la suivante, ou en fin de la
 * section de la suivante si elle en est la dernière. `null` au bord.
 */
export function versPourDeplacer(
  chemins: readonly string[],
  chemin: string,
  sens: -1 | 1,
): string | null {
  const liste = ordonnes(chemins);
  const i = liste.findIndex(([c]) => c === chemin);
  if (i < 0) return null;
  if (sens === -1) return liste[i - 1]?.[0] ?? null;
  const suivante = liste[i + 1];
  if (!suivante) return null;
  const apres = liste[i + 2];
  if (apres && apres[1] === suivante[1]) return apres[0];
  return `sections[${suivante[1]}]`;
}

/**
 * `vers` d'une diapositive ajoutée juste après la diapositive `chemin` : la suivante de sa
 * section, ou la fin de sa section ; après un intercalaire, en tête de sa section ; ailleurs
 * (couverture, conclusion), en fin de la dernière section. `null` sans diapositive de contenu.
 */
export function versApres(chemins: readonly string[], chemin: string | null): string | null {
  const liste = ordonnes(chemins);
  const derniere = liste.at(-1);
  if (!derniere) return null;
  const section = chemin === null ? null : RE_SECTION.exec(chemin);
  if (section) {
    const premiere = liste.find(([, s]) => s === Number(section[1]));
    return premiere ? premiere[0] : `sections[${section[1]}]`;
  }
  const i = liste.findIndex(([c]) => c === chemin);
  const courante = liste[i];
  if (!courante) return `sections[${derniere[1]}]`;
  const suivante = liste[i + 1];
  return suivante && suivante[1] === courante[1] ? suivante[0] : `sections[${courante[1]}]`;
}

/**
 * Chemin qu'aura une diapositive après un changement `ordre` vers `vers` (ou, avec `chemin`
 * `null`, une diapositive ajoutée à `vers`), pour rester dessus. `vers` est lu avant le départ
 * de la diapositive, comme le fait Python ; une section vidée disparaît.
 */
export function cheminApresDeplacement(
  chemins: readonly string[],
  chemin: string | null,
  vers: string,
): string | null {
  const liste = ordonnes(chemins);
  const compte = (s: number) => liste.filter(([, si]) => si === s).length;
  const depart = chemin === null ? null : position(chemin);
  if (chemin !== null && !depart) return null;
  const cible = position(vers);
  const section = RE_SECTION.exec(vers);
  if (!cible && !section) return null;
  let s = cible ? cible[0] : Number(section?.[1]);
  let j: number;
  if (cible) {
    if (vers === chemin) return chemin;
    j = depart && depart[0] === s && depart[1] < cible[1] ? cible[1] - 1 : cible[1];
  } else {
    j = depart && depart[0] === s ? compte(s) - 1 : compte(s);
  }
  if (depart && depart[0] !== s && depart[0] < s && compte(depart[0]) === 1) s -= 1;
  return `sections[${s}].diapositives[${j}]`;
}
