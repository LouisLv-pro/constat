// Fausse réponse de `lire_tableau_de_bord` pour la galerie de développement (spec 112) : les
// graphiques du support de démonstration, placés comme l'agent le ferait. Rien n'est filtré pour de
// vrai : la réponse redit les choix reçus et fait varier les chiffres clés.

import { SUPPORT_DEMO } from "@/features/visionneuse/galerie/donnees";
import type { Composition, Graphique } from "@/features/visionneuse/types";
import type {
  ChoixFiltre,
  ClientProjet,
  FiltreLu,
  PlaceVignette,
  TableauLu,
  VersionTableau,
  VignetteLue,
} from "@/lib/projets";
import { CATALOGUE_DEMO } from "./catalogue";

const GRAPHIQUES = SUPPORT_DEMO.diapositives.flatMap((d) =>
  "graphiques" in d ? d.graphiques : [],
);

function graphique(composition: Composition): Graphique {
  const trouve = GRAPHIQUES.find((g) => g.composition === composition);
  if (!trouve) throw new Error(`Aucun graphique ${composition} dans la galerie.`);
  return trouve;
}

let rang = 0;
function vignette(
  titre: string,
  place: [colonne: number, ligne: number, largeur: number, hauteur: number],
  dessin: Composition | Graphique | null,
  champs: Partial<VignetteLue> = {},
): VignetteLue {
  rang += 1;
  const [colonne, ligne, largeur, hauteur] = place;
  return {
    id: `v${rang}`,
    titre,
    place: { colonne, ligne, largeur, hauteur } satisfies PlaceVignette,
    etat: dessin === null ? "vide" : "pret",
    graphique: typeof dessin === "string" ? graphique(dessin) : dessin,
    polarite: "HIGHER_IS_BETTER",
    colonnes: ["mois", "ca"],
    lignes: dessin === null ? [] : [["2026-01-01", "120"]],
    description: `${titre}, en euros, toutes villes confondues`,
    sql: "SELECT date_trunc('month', date) AS mois, sum(montant) AS ca FROM ventes JOIN produits USING (produit_id) GROUP BY 1 ORDER BY 1",
    mentions: [],
    erreur: null,
    ...champs,
  };
}

function chiffre(
  valeur: number,
  libelle: string,
  unite: string | null,
  compact = false,
): Graphique {
  return {
    chemin: "",
    analyse: "chiffre",
    composition: "chiffre_cle",
    candidates: ["chiffre_cle", "tableau"],
    choisie_par: "regle",
    encodage: { categorie: null, valeurs: ["v"], serie: null, unites: { v: unite } },
    mise_en_avant: null,
    donnees: { libelle, valeur, ...(compact ? { format: "compact" as const } : {}) },
  };
}

const HORS_FILTRE = [{ code: "hors_filtre", texte: "Ne suit pas le filtre Ville" }];

const ONGLETS: { id: string; titre: string; vignettes: (part: number) => VignetteLue[] }[] = [
  {
    id: "o1",
    titre: "Vue d'ensemble",
    vignettes: (part) => [
      vignette(
        "Chiffre d'affaires",
        [1, 1, 3, 1],
        chiffre(1_284_500 * part, "CA total", "€", true),
      ),
      vignette("Panier moyen", [4, 1, 3, 1], chiffre(98_765.43, "Panier moyen", "€")),
      vignette("Commandes", [7, 1, 3, 1], chiffre(Math.round(18_240 * part), "Commandes", null)),
      vignette("Objectif annuel", [10, 1, 3, 1], chiffre(1_500_000, "Objectif 2026", "€", true), {
        mentions: HORS_FILTRE,
      }),
      vignette("CA par mois et par canal", [1, 2, 8, 3], "courbe"),
      vignette("Répartition par canal", [9, 2, 4, 3], "anneau"),
      vignette("Les villes par CA", [1, 5, 6, 3], "barres"),
      vignette("Détail des magasins", [7, 5, 6, 3], "tableau"),
    ],
  },
  {
    id: "o2",
    titre: "Produits",
    vignettes: () => [
      vignette("Marge du dernier mois", [1, 1, 4, 1], "kpi_tendance"),
      vignette("Quatre repères", [5, 1, 8, 1], "rangee_kpi"),
      vignette("Réalisé et objectif", [1, 2, 6, 3], "realise_objectif"),
      vignette("Ventes par jour et par rayon", [7, 2, 6, 3], "carte_chaleur"),
      vignette("Colonnes groupées", [1, 5, 4, 3], "barres_groupees"),
      vignette("Part de chaque canal", [5, 5, 4, 3], "aire"),
      vignette("D'une année à l'autre", [9, 5, 4, 3], "pente"),
      vignette("Une courbe par région", [1, 8, 12, 4], "petits_multiples"),
    ],
  },
  {
    id: "o3",
    titre: "Après un dépôt",
    vignettes: () => [
      vignette("Total", [1, 1, 3, 1], chiffre(42, "Commandes", null)),
      vignette("Clients", [1, 2, 3, 1], null, {
        etat: "erreur",
        erreur: {
          code: "source",
          texte: "La source « clients » n'est plus dans le projet.",
          demande: null,
        },
      }),
      vignette("Retours", [1, 3, 3, 1], null),
      vignette("CA par rayon", [4, 1, 9, 3], null, {
        etat: "erreur",
        erreur: {
          code: "colonne",
          texte: "La colonne « rayon » a disparu de la source « ventes ».",
          demande:
            "Dans le tableau de bord Ventes, corrige la vignette « CA par rayon » : la colonne rayon a disparu de ventes.",
        },
      }),
      vignette("Dessin qui échoue", [1, 4, 6, 3], {
        ...graphique("courbe"),
        donnees: null,
      } as unknown as Graphique),
      vignette("Contributions à l'écart", [7, 4, 6, 3], "contributions", {
        mentions: [
          { code: "filtre_partiel", texte: "Suit en partie le filtre Ville" },
          { code: "forme_remplacee", texte: "La forme demandée n'est plus possible : anneau" },
        ],
      }),
    ],
  },
];

const VILLES = ["Lyon", "Paris", "Marseille", "Saint-Étienne", "Nîmes", "Clermont-Ferrand"];
const OPTIONS = [
  ...VILLES,
  ...Array.from({ length: 994 }, (_, i) => `Commune ${String(i + 1).padStart(3, "0")}`),
].map((valeur, i) => ({ valeur, lignes: 12_000 - i * 11 }));

function filtresLus(choix: Record<string, ChoixFiltre>): FiltreLu[] {
  const ville = choix.f1;
  const periode = choix.f2 ?? { periode: "12_mois" };
  return [
    {
      id: "f1",
      libelle: "Ville",
      genre: "valeurs",
      actif: true,
      raison: null,
      options: OPTIONS,
      valeurs: ville && "valeurs" in ville ? ville.valeurs : [],
      retirees: 0,
    },
    {
      id: "f2",
      libelle: "Période",
      genre: "periode",
      actif: true,
      raison: null,
      periode: "periode" in periode ? periode.periode : null,
      debut: "debut" in periode ? periode.debut : "2025-12-01",
      fin: "fin" in periode ? periode.fin : "2026-11-30",
      bornes: { debut: "2024-01-01", fin: "2026-11-30" },
    },
    {
      id: "f3",
      libelle: "Vendeur",
      genre: "valeurs",
      actif: false,
      raison: "La colonne « vendeur » est devenue sensible.",
      options: [],
      valeurs: [],
      retirees: 0,
    },
    {
      id: "f4",
      libelle: "Canal",
      genre: "valeurs",
      actif: true,
      raison: null,
      options: [{ valeur: "Web", lignes: 410 }],
      valeurs: ["Web"],
      retirees: 1,
    },
  ];
}

function calculer(demande: { onglet?: string; filtres?: Record<string, ChoixFiltre> }): TableauLu {
  rang = 0;
  const onglet = ONGLETS.find((o) => o.id === demande.onglet) ?? ONGLETS[0];
  const filtres = filtresLus(demande.filtres ?? {});
  const villes = filtres[0]?.genre === "valeurs" ? filtres[0].valeurs.length : 0;
  return {
    id: "ventes",
    titre: "Ventes",
    version: 1,
    donnees_du: "2026-12-26T14:02:00+00:00",
    alertes: [
      {
        code: "qualite",
        texte: "La source « ventes » a échoué à un contrôle bloquant au dernier dépôt.",
      },
    ],
    onglets: ONGLETS.map(({ id, titre }) => ({ id, titre, grille: "equilibree" })),
    onglet: onglet?.id ?? "o1",
    filtres,
    vignettes: onglet?.vignettes(villes === 0 ? 1 : villes * 0.17) ?? [],
  };
}

const VERSIONS: VersionTableau[] = [
  { version: 1, titre: "Ventes", cree_le: "2026-12-24T09:12:00+00:00", origine: "agent" },
  { version: 2, titre: "Ventes", cree_le: "2026-12-26T14:02:00+00:00", origine: "grille" },
];

/**
 * Répond après `delai` ms, comme l'agent : l'ancien dessin atténué se voit. Changer une grille et
 * rétablir une version attendent quatre fois plus, comme derrière un tour de l'agent, et n'écrivent rien.
 */
export function clientDeGalerie(delai: number): ClientProjet {
  const attendre = (ms: number) => new Promise((suite) => window.setTimeout(suite, ms));
  const rendre = (resultat: unknown) => ({ ok: true, erreur: null, resultat });
  return {
    runs: {
      wait: async (_fil, _assistant, charge) => {
        const demande = charge?.input as Parameters<typeof calculer>[0] & { action: string };
        await attendre(delai);
        switch (demande.action) {
          case "lire_trames":
            return rendre(CATALOGUE_DEMO);
          case "versions_tableau_de_bord":
            return rendre(VERSIONS);
          case "lire_tableau_de_bord":
            return rendre({ tableau_de_bord: calculer(demande) });
          default:
            await attendre(3 * delai);
            return rendre(null);
        }
      },
    },
  };
}
