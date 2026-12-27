// Spec 112 : ce que montre un filtre, du choix de l'utilisateur et de la réponse de l'agent. Aucune
// période n'est calculée ici : un préréglage part par son nom, ses dates viennent de la réponse.
// Fonctions pures.

import { pluriel } from "@/lib/format";
import type {
  ChoixFiltre,
  FiltreLu,
  FiltrePeriode,
  FiltreValeurs,
  PeriodeFiltre,
} from "@/lib/projets";

export const PERIODES: readonly { id: PeriodeFiltre; libelle: string }[] = [
  { id: "tout", libelle: "Tout" },
  { id: "dernier_mois", libelle: "Dernier mois" },
  { id: "3_mois", libelle: "3 derniers mois" },
  { id: "12_mois", libelle: "12 derniers mois" },
  { id: "annee", libelle: "Année en cours" },
];

/** Les valeurs cochées : le choix, sinon celles de la réponse. Une valeur disparue n'y est plus. */
export function valeursCochees(filtre: FiltreValeurs, choix: ChoixFiltre | undefined): string[] {
  const demandees = choix && "valeurs" in choix ? choix.valeurs : filtre.valeurs;
  const presentes = new Set(filtre.options.map((o) => o.valeur));
  return demandees.filter((v) => presentes.has(v));
}

export function basculerValeur(cochees: readonly string[], valeur: string): string[] {
  return cochees.includes(valeur) ? cochees.filter((v) => v !== valeur) : [...cochees, valeur];
}

/** Une période choisie : un préréglage, ou deux dates `AAAA-MM-JJ`. */
export type PeriodeChoisie = { periode: PeriodeFiltre } | { debut: string; fin: string };

export function periodeChoisie(
  filtre: FiltrePeriode,
  choix: ChoixFiltre | undefined,
): PeriodeChoisie {
  if (choix && !("valeurs" in choix)) return choix;
  if (PERIODES.some((p) => p.id === filtre.periode)) {
    return { periode: filtre.periode as PeriodeFiltre };
  }
  return filtre.debut !== null && filtre.fin !== null
    ? { debut: filtre.debut, fin: filtre.fin }
    : { periode: "tout" };
}

/** `AAAA-MM-JJ` vers une date du calendrier local : `new Date(iso)` reculerait d'un jour à l'ouest. */
export function lireJour(iso: string | null | undefined): Date | undefined {
  const lu = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso ?? "");
  return lu ? new Date(Number(lu[1]), Number(lu[2]) - 1, Number(lu[3])) : undefined;
}

export function ecrireJour(date: Date): string {
  const deux = (n: number) => String(n).padStart(2, "0");
  return `${String(date.getFullYear()).padStart(4, "0")}-${deux(date.getMonth() + 1)}-${deux(date.getDate())}`;
}

function jourLisible(iso: string): string {
  const jour = lireJour(iso);
  if (!jour) return iso;
  const texte = jour.toLocaleDateString("fr-FR", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
  return texte.replace(/^1 /, "1er ");
}

export function plageLisible(debut: string, fin: string): string {
  return debut === fin
    ? `le ${jourLisible(debut)}`
    : `du ${jourLisible(debut)} au ${jourLisible(fin)}`;
}

/** Ce que le filtre retient, à côté de son libellé ; `null` : tout. */
export function resumeFiltre(filtre: FiltreLu, choix: ChoixFiltre | undefined): string | null {
  if (!filtre.actif) return null;
  if (filtre.genre === "valeurs") {
    const cochees = valeursCochees(filtre, choix);
    if (cochees.length === 0) return null;
    return cochees.length === 1 ? (cochees[0] ?? null) : pluriel(cochees.length, "valeur");
  }
  const periode = periodeChoisie(filtre, choix);
  if (!("periode" in periode)) return plageLisible(periode.debut, periode.fin);
  if (periode.periode === "tout") return null;
  return PERIODES.find((p) => p.id === periode.periode)?.libelle ?? null;
}

/** Ce qu'un filtre a d'anormal, à lire sous la barre ; `null` s'il n'a rien. */
export function noteFiltre(filtre: FiltreLu): string | null {
  if (!filtre.actif) {
    return `Filtre ${filtre.libelle} désactivé.${filtre.raison ? ` ${filtre.raison}` : ""}`;
  }
  if (filtre.genre !== "valeurs" || !filtre.retirees) return null;
  return filtre.retirees === 1
    ? `Filtre ${filtre.libelle} : une valeur choisie n'est plus dans les données.`
    : `Filtre ${filtre.libelle} : ${filtre.retirees} valeurs choisies ne sont plus dans les données.`;
}

/** Minuscules sans accent : la recherche ne les distingue pas. */
function normaliser(texte: string): string {
  return texte.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
}

export function chercherOptions(
  options: FiltreValeurs["options"],
  requete: string,
): FiltreValeurs["options"] {
  const cherche = normaliser(requete);
  return cherche === "" ? options : options.filter((o) => normaliser(o.valeur).includes(cherche));
}
