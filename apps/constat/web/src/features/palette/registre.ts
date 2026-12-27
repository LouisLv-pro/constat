// Spec 43 : registre unique de commandes de l'interface.
// La palette, les raccourcis clavier, la boîte d'aide `?` et la rubrique « Raccourcis » lisent
// tous ce même registre. Aucune commande n'appelle le modèle.

export type GroupeCommande =
  "Navigation" | "Projet" | "Conversation" | "Support" | "Automatisation" | "Skills" | "Affichage";

export interface EtatCommandes {
  projetOuvert: boolean;
  supportAffiche: boolean;
  tourEnCours: boolean;
  fileNonVide: boolean;
  aDernierMessage: boolean;
  versionSupport: number;
  nombreVersionsSupport: number;
  paletteOuverte: boolean;
}

export interface Commande {
  id: string;
  libelle: string;
  groupe: GroupeCommande;
  motsCles: readonly string[];
  raccourci: string | null;
  disponible: (etat: EtatCommandes) => boolean;
  lancer: () => void;
}

export interface EntreeRaccourci {
  id: string;
  libelle: string;
  groupe: GroupeCommande;
  raccourci: string;
}

interface DefinitionCommande {
  id: string;
  libelle: string;
  groupe: GroupeCommande;
  motsCles: readonly string[];
  raccourci: string | null;
  disponible: (etat: EtatCommandes) => boolean;
}

const DEFINITIONS: readonly DefinitionCommande[] = [
  {
    id: "palette.ouvrir",
    libelle: "Ouvrir la palette de commandes",
    groupe: "Navigation",
    motsCles: ["palette", "rechercher", "commande", "aller"],
    raccourci: "Mod+K",
    disponible: (e) => !e.paletteOuverte,
  },
  {
    id: "parametres.ouvrir",
    libelle: "Ouvrir les paramètres",
    groupe: "Navigation",
    motsCles: ["réglages", "options", "configuration", "préférences"],
    raccourci: "Mod+,",
    disponible: () => true,
  },
  {
    id: "raccourcis.aide",
    libelle: "Afficher l'aide des raccourcis",
    groupe: "Navigation",
    motsCles: ["clavier", "touches", "aide", "raccourcis"],
    raccourci: "?",
    disponible: () => true,
  },
  {
    id: "navigation.zoneSuivante",
    libelle: "Aller à la zone suivante",
    groupe: "Navigation",
    motsCles: ["focus", "région", "zone", "suivante"],
    raccourci: "F6",
    disponible: () => true,
  },
  {
    id: "navigation.zonePrecedente",
    libelle: "Aller à la zone précédente",
    groupe: "Navigation",
    motsCles: ["focus", "région", "zone", "précédente"],
    raccourci: "Shift+F6",
    disponible: () => true,
  },
  {
    id: "navigation.projets",
    libelle: "Aller aux projets",
    groupe: "Navigation",
    motsCles: ["projets", "liste", "barre", "retour", "changer de projet"],
    raccourci: null,
    disponible: () => true,
  },
  {
    id: "projet.nouveau",
    libelle: "Nouveau projet",
    groupe: "Projet",
    motsCles: ["créer", "espace", "projet"],
    raccourci: "Mod+Shift+N",
    disponible: () => true,
  },
  {
    id: "projet.exempleRiche",
    libelle: "Créer l'exemple riche",
    groupe: "Projet",
    motsCles: ["exemple", "orvane", "riche", "million", "démonstration"],
    raccourci: null,
    disponible: () => true,
  },
  {
    id: "source.deposer",
    libelle: "Déposer une source",
    groupe: "Projet",
    motsCles: ["fichier", "csv", "excel", "parquet", "données", "importer"],
    raccourci: "Mod+U",
    disponible: (e) => e.projetOuvert,
  },
  {
    id: "document.deposer",
    libelle: "Déposer un document",
    groupe: "Projet",
    motsCles: ["connaissances", "pdf", "pptx", "docx", "markdown", "importer"],
    raccourci: null,
    disponible: (e) => e.projetOuvert,
  },
  {
    id: "conversation.nouvelle",
    libelle: "Nouvelle conversation",
    groupe: "Conversation",
    motsCles: ["fil", "nouveau", "question", "recommencer"],
    raccourci: "Mod+N",
    disponible: (e) => e.projetOuvert,
  },
  {
    id: "conversation.arreter",
    libelle: "Arrêter le tour",
    groupe: "Conversation",
    motsCles: ["stop", "interrompre", "annuler", "réponse"],
    raccourci: "Mod+.",
    disponible: (e) => e.projetOuvert && e.tourEnCours,
  },
  {
    id: "conversation.envoyerFile",
    libelle: "Envoyer la file",
    groupe: "Conversation",
    motsCles: ["messages", "attente", "reprendre", "file"],
    raccourci: null,
    disponible: (e) => e.projetOuvert && !e.tourEnCours && e.fileNonVide,
  },
  {
    id: "conversation.reprendreDernier",
    libelle: "Reprendre le dernier message",
    groupe: "Conversation",
    motsCles: ["rappeler", "dernière question", "modifier", "saisie"],
    raccourci: null,
    disponible: (e) => e.projetOuvert && e.aDernierMessage,
  },
  {
    id: "support.pleinEcran",
    libelle: "Support en plein écran",
    groupe: "Support",
    motsCles: ["présenter", "diaporama", "agrandir"],
    raccourci: "Mod+Shift+F",
    disponible: (e) => e.projetOuvert && e.supportAffiche,
  },
  {
    id: "support.telecharger",
    libelle: "Télécharger le support",
    groupe: "Support",
    motsCles: ["exporter", "html", "diaporama", "enregistrer"],
    raccourci: null,
    disponible: (e) => e.projetOuvert && e.supportAffiche,
  },
  {
    id: "support.modifierTextes",
    libelle: "Modifier les textes du support",
    groupe: "Support",
    motsCles: ["éditer", "corriger", "titres", "textes"],
    raccourci: null,
    disponible: (e) => e.projetOuvert && e.supportAffiche,
  },
  {
    id: "support.preuves",
    libelle: "Ouvrir les preuves du support",
    groupe: "Support",
    motsCles: ["vérification", "chiffres", "analyses", "provenance", "confiance"],
    raccourci: "Mod+Shift+P",
    disponible: (e) => e.projetOuvert && e.supportAffiche,
  },
  {
    id: "support.automatiser",
    libelle: "Automatiser le support",
    groupe: "Support",
    motsCles: ["rejouer", "rejeu", "automatisation"],
    raccourci: null,
    disponible: (e) => e.projetOuvert && e.supportAffiche,
  },
  {
    id: "support.versionPrecedente",
    libelle: "Version précédente du support",
    groupe: "Support",
    motsCles: ["historique", "version", "précédente", "reculer"],
    raccourci: "Mod+[",
    disponible: (e) => e.projetOuvert && e.supportAffiche && e.versionSupport > 1,
  },
  {
    id: "support.versionSuivante",
    libelle: "Version suivante du support",
    groupe: "Support",
    motsCles: ["historique", "version", "suivante", "avancer"],
    raccourci: "Mod+]",
    disponible: (e) =>
      e.projetOuvert && e.supportAffiche && e.versionSupport < e.nombreVersionsSupport,
  },
  {
    id: "affichage.replierBarre",
    libelle: "Replier ou déplier la barre du projet",
    groupe: "Affichage",
    motsCles: ["barre", "latérale", "masquer", "afficher", "panneau"],
    raccourci: "Mod+\\",
    disponible: () => true,
  },
  {
    id: "affichage.replierPanneau",
    libelle: "Replier le panneau du support",
    groupe: "Affichage",
    motsCles: ["fermer", "masquer", "panneau", "support"],
    raccourci: null,
    disponible: (e) => e.projetOuvert && e.supportAffiche,
  },
  {
    id: "affichage.basculerEtapes",
    libelle: "Montrer ou résumer les étapes",
    groupe: "Affichage",
    motsCles: ["outils", "étapes", "détail", "résumer", "tout montrer"],
    raccourci: null,
    disponible: (e) => e.projetOuvert,
  },
];

/** Crée la liste complète des commandes fixes du registre, reliées aux actions fournies. */
export function creerRegistre(actions: Partial<Record<string, () => void>> = {}): Commande[] {
  return DEFINITIONS.map((def) => ({
    ...def,
    lancer: () => {
      actions[def.id]?.();
    },
  }));
}

/** Ne garde que les commandes disponibles pour l'état courant de l'interface. */
export function commandesDisponibles(
  commandes: readonly Commande[],
  etat: EtatCommandes,
): Commande[] {
  return commandes.filter((c) => c.disponible(etat));
}

/** Liste les seules commandes qui portent un raccourci (rubrique Raccourcis et aide `?`). */
export function raccourcisDuRegistre(commandes: readonly Commande[]): EntreeRaccourci[] {
  return commandes
    .filter((c): c is Commande & { raccourci: string } => c.raccourci !== null)
    .map(({ id, libelle, groupe, raccourci }) => ({ id, libelle, groupe, raccourci }));
}
