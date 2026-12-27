// Logique pure de « À partir d'un site » (spec 19) : adresses, rôles, contraste, aperçu.
import type { PropositionMarque, RolesMarque } from "@/lib/projets";

/** `MAX_LIENS` côté agent : adresses par appel. */
export const MAX_ADRESSES = 5;

const FORMAT_COULEUR = /^#[0-9A-Fa-f]{6}$/;

export const ROLES_COULEUR = ["primaire", "fond", "texte", "accent"] as const;
export const ROLES_POLICE = ["titres", "corps"] as const;
export type RoleMarque = keyof RolesMarque;

/** Adresses saisies (une par ligne, ou séparées par espace ou virgule), sans doublon. */
export function adressesDepuisTexte(texte: string): string[] {
  const vues = new Set<string>();
  for (const morceau of texte.split(/[\s,]+/)) {
    if (morceau) vues.add(morceau);
  }
  return [...vues];
}

/** Ajoute une adresse à la liste si elle n'y est pas déjà (« Lire aussi »). */
export function ajouterAdresse(adresses: string[], adresse: string): string[] {
  return adresses.includes(adresse) ? adresses : [...adresses, adresse];
}

/** « Lire aussi » n'a de sens que pour une adresse absolue : un lien relatif échouerait toujours. */
export function peutLireAussi(adresse: string): boolean {
  return /^https?:\/\//i.test(adresse);
}

/** Rôles de départ : la proposition, avec `null` pour un rôle vide. */
export function rolesInitiaux(proposition: PropositionMarque): RolesMarque {
  const ou = (valeur: string | null | undefined) => (valeur ? valeur : null);
  return {
    primaire: ou(proposition.primaire),
    fond: ou(proposition.fond),
    texte: ou(proposition.texte),
    accent: ou(proposition.accent),
    titres: ou(proposition.titres),
    corps: ou(proposition.corps),
  };
}

/** Rôles après une proposition de l'assistant : un rôle `null`, vide ou absent garde l'actuel. */
export function fusionnerRoles(actuels: RolesMarque, proposition: PropositionMarque): RolesMarque {
  const choisir = (propose: string | null | undefined, actuel: string | null) =>
    propose ? propose : actuel;
  return {
    primaire: choisir(proposition.primaire, actuels.primaire),
    fond: choisir(proposition.fond, actuels.fond),
    texte: choisir(proposition.texte, actuels.texte),
    accent: choisir(proposition.accent, actuels.accent),
    titres: choisir(proposition.titres, actuels.titres),
    corps: choisir(proposition.corps, actuels.corps),
  };
}

export function estCouleur(valeur: string | null | undefined): valeur is string {
  return typeof valeur === "string" && FORMAT_COULEUR.test(valeur);
}

// Ce calcul double exprès celui du Python : il sert à recalculer quand l'utilisateur change un rôle.
function canal(octet: number): number {
  const c = octet / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

function luminance(couleur: string): number {
  const r = parseInt(couleur.slice(1, 3), 16);
  const v = parseInt(couleur.slice(3, 5), 16);
  const b = parseInt(couleur.slice(5, 7), 16);
  return 0.2126 * canal(r) + 0.7152 * canal(v) + 0.0722 * canal(b);
}

/** Contraste WCAG du texte sur le fond, deux décimales ; `null` si l'une des couleurs manque. */
export function contraste(texte: string | null, fond: string | null): number | null {
  if (!estCouleur(texte) || !estCouleur(fond)) return null;
  const a = luminance(texte);
  const b = luminance(fond);
  const rapport = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  return Math.round(rapport * 100) / 100;
}

export const SEUIL_CONTRASTE = 4.5;

/** Avertissement sous 4,5, vide sinon (et vide sans contraste calculable). */
export function avertissementContraste(valeur: number | null): string | null {
  if (valeur === null || valeur >= SEUIL_CONTRASTE) return null;
  return `Le contraste du texte sur le fond est de ${String(valeur).replace(".", ",")}, sous ${String(SEUIL_CONTRASTE).replace(".", ",")} : la lecture sera difficile.`;
}

/** Ce qui empêche d'enregistrer, ou `null`. Le code de l'agent revérifie tout. */
export function problemeRoles(roles: RolesMarque): string | null {
  if (!roles.primaire)
    return "Choisis une couleur primaire : sans elle, rien ne peut être composé.";
  // Le serveur exige aussi fond, texte, titres et corps (seul l'accent est facultatif).
  for (const role of ["fond", "texte", "titres", "corps"] as const) {
    if (!roles[role])
      return `Choisis le rôle « ${role} » : le serveur l'exige avant d'enregistrer.`;
  }
  for (const role of ROLES_COULEUR) {
    const valeur = roles[role];
    if (valeur && !estCouleur(valeur)) return `La couleur « ${role} » est illisible.`;
  }
  return null;
}

/** Rôles à envoyer à `composer_marque` : un rôle vide est retiré (l'accent est facultatif). */
export function rolesAComposer(roles: RolesMarque): Partial<RolesMarque> {
  const resultat: Partial<RolesMarque> = {};
  for (const [role, valeur] of Object.entries(roles) as [RoleMarque, string | null][]) {
    if (valeur) resultat[role] = valeur;
  }
  return resultat;
}

/** Couleur sûre pour un style en ligne : un format invalide donne `undefined`. */
export function couleurSure(valeur: string | null | undefined): string | undefined {
  return estCouleur(valeur) ? valeur : undefined;
}

/** Police sûre pour un style en ligne : nom simple, entre guillemets. */
export function policeSure(nom: string | null | undefined): string | undefined {
  // Même règle que `visionneuse/theme.ts` et `marque.py` : lettres, chiffres, espace, `_`, `.`, `-`.
  return nom && /^[\p{L}\p{Nd} _.-]{1,60}$/u.test(nom) ? `"${nom}", sans-serif` : undefined;
}
