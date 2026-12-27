// Scénarios du faux modèle, écrits pour le projet d'exemple « ventes » (date, ville, canal, ca,
// marge). Le premier dont `quand` est dans le message l'emporte : du plus précis au plus général.
import type { Scenario } from "./fauxModele.ts";

const VILLES = {
  nom: "interroger",
  args: {
    sql: "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC",
    id: "ca-par-ville",
    description: "Chiffre d'affaires par ville, en euros, 2023 et 2024",
  },
};
const MOIS = {
  nom: "interroger",
  args: {
    sql: "SELECT date, sum(ca) AS ca FROM ventes GROUP BY date ORDER BY date",
    id: "ca-par-mois",
    description: "Chiffre d'affaires par mois, en euros, 2023 et 2024",
  },
};
const CANAUX = {
  nom: "interroger",
  args: {
    sql: "SELECT canal, sum(ca) AS ca, sum(marge) AS marge FROM ventes GROUP BY canal ORDER BY ca DESC",
    id: "ca-par-canal",
    description: "Chiffre d'affaires et marge par canal, en euros, 2023 et 2024",
  },
};

const DIAPO_VILLES = {
  analyse: "ca-par-ville",
  titre: "Lyon porte le chiffre d'affaires avec 362 730 €",
  sous_titre: "CA en euros, 2023 et 2024",
  commentaire: "Nantes suit avec 246 150 €.",
};
const DIAPO_MOIS = {
  analyse: "ca-par-mois",
  titre: "Le chiffre d'affaires culmine en novembre 2024",
  sous_titre: "CA mensuel en euros, 2023 et 2024",
  commentaire: "Le mois d'août marque un creux chaque année.",
};
const DIAPO_CANAUX = {
  analyse: "ca-par-canal",
  titre: "Le magasin vend plus que le web",
  sous_titre: "CA et marge en euros, 2023 et 2024",
  commentaire: "Le magasin réalise 387 560 € de ventes.",
};

const support = (titre: string, diapositives: object[] = [DIAPO_VILLES, DIAPO_MOIS]) => ({
  nom: "composer_support",
  args: {
    titre,
    sous_titre: "Ventes de 2023 et 2024",
    sections: [
      { titre: "Villes et saison", diapositives },
      { titre: "Canaux", diapositives: [DIAPO_CANAUX] },
    ],
    conclusion: ["Renforcer l'offre du web.", "Préparer le mois d'août plus tôt."],
  },
});

export const SCENARIOS: Scenario[] = [
  // --- Supports ------------------------------------------------------------------------------
  {
    quand: "compte rendu",
    etapes: [
      { texte: "Je calcule les ventes.", outils: [VILLES, MOIS, CANAUX] },
      { outils: [support("Compte rendu des ventes")] },
      { texte: "Le compte rendu est publié." },
    ],
  },
  {
    quand: "support refusé",
    etapes: [
      { outils: [VILLES, MOIS, CANAUX] },
      {
        outils: [
          support("Ventes des boutiques", [
            { ...DIAPO_VILLES, titre: "Lyon atteint 999 111 € de chiffre d'affaires" },
          ]),
        ],
      },
      { texte: "Je corrige le titre.", outils: [support("Ventes des boutiques", [DIAPO_VILLES])] },
      { texte: "Le support est publié après correction." },
    ],
  },
  {
    quand: "un support",
    etapes: [
      { texte: "Je calcule les ventes par ville, par mois et par canal.", outils: [VILLES, MOIS] },
      { outils: [CANAUX] },
      { outils: [support("Ventes des boutiques")] },
      { texte: "Le support est publié : Lyon porte les ventes, avec 362 730 €." },
    ],
  },
  // --- Analyses et textes --------------------------------------------------------------------
  {
    quand: "ventes par ville",
    etapes: [
      { texte: "Je regarde les villes.", outils: [VILLES] },
      { texte: "Lyon vend pour **362 730 €** et Nantes pour **246 150 €**." },
    ],
  },
  {
    quand: "chiffre inventé",
    etapes: [{ outils: [VILLES] }, { texte: "Lyon vend pour 777 777 €, un record." }],
  },
  {
    quand: "fichier interdit",
    etapes: [
      {
        outils: [
          {
            nom: "interroger",
            args: {
              sql: "SELECT * FROM read_csv('/etc/hosts')",
              id: "interdit",
              description: "Lecture hors des sources",
            },
          },
        ],
      },
      { texte: "Cette lecture est refusée." },
    ],
  },
  {
    quand: "appel illisible",
    etapes: [
      { outils: [{ nom: "interroger", args: {}, brut: '{"sql": "SELECT ville' }] },
      { texte: "Réponse après reprise." },
    ],
  },
  // --- Enregistrements (spec 92) ---------------------------------------------------------------
  {
    quand: "hors taxes",
    etapes: [
      { outils: [{ nom: "memoriser", args: { note: "Le CA s'entend hors taxes." } }] },
      { texte: "C'est retenu." },
    ],
  },
  {
    quand: "panne de caisse",
    etapes: [
      {
        outils: [
          {
            nom: "enregistrer",
            args: {
              objet: "evenement",
              contenu: {
                debut: "2024-05-13",
                fin: "2024-05-14",
                titre: "Panne de caisse",
                description: "Les caisses de Lyon sont en panne deux jours.",
              },
            },
          },
        ],
      },
      { texte: "L'événement est noté." },
    ],
  },
  {
    quand: "panier moyen",
    etapes: [
      {
        outils: [
          {
            nom: "enregistrer",
            args: {
              objet: "metrique",
              contenu: {
                id: "ca_moyen",
                libelle: "CA moyen",
                table: "ventes",
                expression: "avg(ca)",
                filtre: "",
                unite: "EUR",
                polarite: "HIGHER_IS_BETTER",
              },
            },
          },
        ],
      },
      { texte: "La métrique est traitée." },
    ],
  },
  // --- Formes de réponse et pannes ----------------------------------------------------------------
  {
    quand: "réfléchis",
    etapes: [
      {
        reflexion: "Je compare les deux villes avant de répondre. Lyon paraît devant.",
        texte: "Après réflexion, Lyon est devant.",
      },
    ],
  },
  {
    quand: "réponse longue",
    etapes: [
      {
        pause: 25,
        texte: Array.from(
          { length: 60 },
          (_, i) =>
            `Paragraphe ${i + 1} : la réponse avance ligne après ligne, sans se presser.\n\n`,
        ).join(""),
      },
    ],
  },
  {
    quand: "mise en forme",
    etapes: [
      {
        texte:
          "## Titre\n\nUn *texte* avec `du code`.\n\n- un\n- deux\n\n| ville | rang |\n| --- | --- |\n| Lyon | premier |\n| Nantes | second |\n\n```sql\nSELECT ville FROM ventes\n```\n",
      },
    ],
  },
  {
    quand: "panne du fournisseur",
    etapes: [{ erreur: { statut: 500, message: "Panne simulée." } }],
  },
  {
    quand: "clé refusée",
    etapes: [{ erreur: { statut: 401, message: "Incorrect API key provided." } }],
  },
  {
    quand: "trop de demandes",
    etapes: [{ erreur: { statut: 429, message: "Rate limit reached." } }],
  },
  {
    quand: "coupure",
    etapes: [{ texte: "La réponse commence puis la connexion tombe net.", coupeApres: 3 }],
  },
  { quand: "bonjour", etapes: [{ texte: "Bonjour. Que veux-tu regarder dans tes ventes ?" }] },
];

/** Réponses des assistants intégrés : choisies d'après le prompt système, pas la demande. */
export const ASSISTANTS: { systeme: string; args: unknown }[] = [
  {
    systeme: "Tu documentes une table",
    args: {
      titre: "Table documentée par le faux modèle",
      description: "Une ligne par mesure, rangée par ville.",
      grain: "une ligne = une mesure",
      colonnes: [
        { nom: "ville", libelle: "Ville proposée", description: "Ville proposée par l'assistant." },
      ],
    },
  },
  { systeme: "Tu choisis les rôles d'une marque", args: { primaire: null, fond: null } },
  {
    systeme: "Tu relis un support",
    args: {
      remarques: [
        {
          chemin: "sections[0].diapositives[0].titre",
          nature: "titre_sans_message",
          texte: "Le titre pourrait dire ce qu'il faut décider.",
        },
      ],
    },
  },
];
