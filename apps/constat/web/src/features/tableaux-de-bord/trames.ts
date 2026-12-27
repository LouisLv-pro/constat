// Spec 112 : recherche et rangement du catalogue des trames. Ce qu'une trame contient et si les données
// la permettent viennent de l'agent. Fonctions pures.

import { normaliser } from "@/features/parametres/rubriques";
import { pluriel } from "@/lib/format";
import type { GrilleTableau, RoleVignette, Trame } from "@/lib/projets";

/** Le message que choisir une trame met dans la saisie : l'agent reconnaît la trame à son nom. */
export function messageTrame(nom: string): string {
  return `Crée un tableau de bord avec la trame ${nom}.`;
}

/** Celui d'une trame choisie juste avant, encore dans la saisie : la nouvelle le remplace. */
export const MESSAGE_TRAME = /^Crée un tableau de bord avec la trame [^.\n]+\.\s*/;

const cherchable = (texte: string) => normaliser(texte).replaceAll("’", "'");

/** Les trames dont le nom, la phrase ou les onglets contiennent tous les mots cherchés. */
export function chercherTrames(trames: readonly Trame[], recherche: string): readonly Trame[] {
  const mots = cherchable(recherche).split(/\s+/).filter(Boolean);
  if (mots.length === 0) return trames;
  return trames.filter(({ nom, pour, onglets }) => {
    const texte = cherchable([nom, pour, ...onglets.map((o) => o.titre)].join(" "));
    return mots.every((mot) => texte.includes(mot));
  });
}

export interface FamilleDeTrames {
  id: string;
  nom: string;
  trames: Trame[];
}

/** Les trames par famille, dans l'ordre du catalogue ; dans chacune, les possibles d'abord. */
export function rangerParFamille(
  familles: readonly { id: string; nom: string }[],
  trames: readonly Trame[],
): FamilleDeTrames[] {
  return familles.map(({ id, nom }) => {
    const siennes = trames.filter((t) => t.famille === id);
    return {
      id,
      nom,
      trames: [...siennes.filter((t) => t.possible), ...siennes.filter((t) => !t.possible)],
    };
  });
}

const NOMS_ROLES: Record<RoleVignette, string> = {
  chiffre: "chiffre",
  evolution: "évolution",
  comparaison: "comparaison",
  detail: "détail",
};

/** « 4 chiffres, 1 évolution, 2 comparaisons » : l'aperçu, pour qui ne le voit pas. */
export function decrireGrille({ places }: GrilleTableau): string {
  return (Object.keys(NOMS_ROLES) as RoleVignette[])
    .map((role) => ({ role, nombre: places.filter((p) => p.role === role).length }))
    .filter(({ nombre }) => nombre > 0)
    .map(({ role, nombre }) => pluriel(nombre, NOMS_ROLES[role]))
    .join(", ");
}
