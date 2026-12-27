// Spec 22 : toute suppression passe par la même confirmation, qui nomme l'objet et dit ce qui est
// perdu. Logique pure : la boîte commune (`components/ConfirmationSuppression.tsx`) s'en sert.

export const GENRES_SUPPRESSION = [
  "source",
  "automatisation",
  "skill",
  "agent",
  "evenement",
  "document",
] as const;

export type GenreSuppression = (typeof GENRES_SUPPRESSION)[number];

export interface Confirmation {
  titre: string;
  perte: string;
}

const TEXTES: Record<GenreSuppression, { objet: string; perte: string }> = {
  source: {
    objet: "la source",
    perte:
      "Le fichier déposé et son profil sont retirés du projet. Pour l'interroger à nouveau, il faudra le redéposer.",
  },
  automatisation: {
    objet: "l'automatisation",
    perte:
      "Le rejeu de ce support sans le modèle n'est plus proposé. Le support et ses versions restent.",
  },
  skill: {
    objet: "le skill",
    perte: "Ses consignes sont effacées et la commande disparaît de la liste « / ».",
  },
  agent: {
    objet: "l'agent",
    perte:
      "Sa configuration (skill, outils, modèle) est effacée. Une conversation qui l'avait choisi revient à l'analyste par défaut.",
  },
  evenement: {
    objet: "l'événement",
    perte: "Il est retiré du journal : l'agent ne s'en servira plus pour expliquer un écart.",
  },
  document: {
    objet: "le document",
    perte: "Son texte et le fichier d'origine sont effacés de la base de connaissances.",
  },
};

/** Titre qui nomme l'objet, et ce que la suppression fait perdre. */
export function confirmationSuppression(genre: GenreSuppression, nom: string): Confirmation {
  const { objet, perte } = TEXTES[genre];
  return { titre: `Supprimer ${objet} « ${nom} » ?`, perte };
}

export interface Suppression<T> {
  /** Ouvre la confirmation pour `objet`, sans rien supprimer. */
  demander: (objet: T) => void;
  /** Ferme la confirmation sans rien supprimer. */
  annuler: () => void;
  /** Supprime l'objet en attente, une seule fois, et ferme. Sans objet en attente : rien. */
  confirmer: () => Promise<void>;
  /** Objet en attente de confirmation, ou `null` (confirmation fermée). */
  enAttente: () => T | null;
}

/**
 * Confirmation d'une suppression. `surChangement` est appelé à chaque ouverture ou fermeture :
 * le composant React s'en sert pour se redessiner.
 */
export function creerSuppression<T>(
  supprimer: (objet: T) => unknown,
  surChangement: () => void = () => undefined,
): Suppression<T> {
  let attente: { objet: T } | null = null;
  return {
    demander(objet) {
      attente = { objet };
      surChangement();
    },
    annuler() {
      if (attente === null) return;
      attente = null;
      surChangement();
    },
    async confirmer() {
      if (attente === null) return;
      const { objet } = attente;
      // Fermée avant l'appel : un second clic pendant la suppression ne relance rien.
      attente = null;
      surChangement();
      await supprimer(objet);
    },
    enAttente: () => (attente === null ? null : attente.objet),
  };
}
