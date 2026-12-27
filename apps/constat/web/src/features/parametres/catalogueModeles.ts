// Spec 60 : logique pure de la liste des modèles d'un fournisseur (liste du catalogue, bascule
// d'une case « actif »), affichée dans sa carte de la rubrique Fournisseurs depuis la spec 72.
// Aucun appel réseau ici : `basculerModele` reçoit la fonction.
import type { FournisseurCatalogue } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";

/** Lignes visibles avant « Afficher plus ». */
export const LIGNES_PAR_PAGE = 50;

export interface EntreeListe {
  id: string;
  nom: string;
  outils: boolean | null;
}

export interface OptionsLignes {
  /** `id` cochés. */
  actifs: readonly string[];
  /** Modèle par défaut du harnais : ne se désactive pas. */
  defaut: string;
  recherche: string;
  actifsSeulement: boolean;
  toutAfficher: boolean;
}

export interface LigneCatalogue {
  id: string;
  nom: string;
  coche: boolean;
  grisee: boolean;
  /** Pourquoi la case est grisée, sinon null. */
  raison: string | null;
}

export const RAISON_SANS_OUTILS = "ce modèle n'appelle pas d'outils";
export const RAISON_DEFAUT = "modèle par défaut du harnais";

/** Filtre, range (actifs en tête, ordre du catalogue gardé) et coupe à 50 lignes. */
export function lignesCatalogue(
  modeles: readonly EntreeListe[],
  options: OptionsLignes,
): { lignes: LigneCatalogue[]; reste: number } {
  const actifs = new Set(options.actifs);
  const terme = options.recherche.trim().toLowerCase();
  const gardes = modeles.filter((m) => {
    if (options.actifsSeulement && !actifs.has(m.id)) return false;
    if (!terme) return true;
    return m.nom.toLowerCase().includes(terme) || m.id.toLowerCase().includes(terme);
  });
  const lignes: LigneCatalogue[] = gardes.map((m) => {
    const raison =
      m.id === options.defaut ? RAISON_DEFAUT : m.outils === false ? RAISON_SANS_OUTILS : null;
    return {
      id: m.id,
      nom: m.nom,
      coche: actifs.has(m.id),
      grisee: raison !== null,
      raison,
    };
  });
  const rangees = [...lignes.filter((l) => l.coche), ...lignes.filter((l) => !l.coche)];
  if (options.toutAfficher) return { lignes: rangees, reste: 0 };
  return {
    lignes: rangees.slice(0, LIGNES_PAR_PAGE),
    reste: Math.max(0, rangees.length - LIGNES_PAR_PAGE),
  };
}

export interface Bascule {
  fournisseur: FournisseurCatalogue;
  actifs: readonly string[];
  id: string;
  coche: boolean;
}

/**
 * Coche ou décoche un modèle : envoie la liste complète des actifs. Après un refus, rend la liste
 * d'avant (la case revient) et le message du refus.
 */
export async function basculerModele(
  { fournisseur, actifs, id, coche }: Bascule,
  definir: (fournisseur: FournisseurCatalogue, actifs: string[]) => Promise<unknown>,
): Promise<{ actifs: string[]; erreur: string | null }> {
  const avant = [...actifs];
  const apres = coche ? [...avant.filter((a) => a !== id), id] : avant.filter((a) => a !== id);
  try {
    await definir(fournisseur, apres);
    return { actifs: apres, erreur: null };
  } catch (e) {
    return { actifs: avant, erreur: messageErreur(e) };
  }
}
