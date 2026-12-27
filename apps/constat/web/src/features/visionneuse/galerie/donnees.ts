// Données fixes de la galerie de développement (spec 55) : un support de démonstration complet,
// dans la forme que `lire_support` rendra, et quatre thèmes. Chiffres inventés mais cohérents.

import type { Diapositive, Encodage, Graphique, Marque, Support } from "../types";

function mois(debut: [number, number], nombre: number): string[] {
  return Array.from({ length: nombre }, (_, i) => {
    const total = debut[0] * 12 + debut[1] - 1 + i;
    return `${Math.floor(total / 12)}-${String((total % 12) + 1).padStart(2, "0")}`;
  });
}

const MOIS = mois([2025, 1], 21);

function graphique(
  chemin: string,
  analyse: string,
  reste: Pick<Graphique, "composition" | "donnees"> &
    Partial<Omit<Graphique, "composition" | "donnees">>,
): Graphique {
  return {
    chemin,
    analyse,
    candidates: [reste.composition, "tableau"],
    choisie_par: "regle",
    encodage: { categorie: null, valeurs: [], serie: null, unites: {} },
    mise_en_avant: null,
    ...reste,
  } as Graphique;
}

function preuve(
  chemin: string,
  champs: Partial<Omit<Extract<Diapositive, { gabarit: "preuve" }>, "gabarit" | "chemin">> & {
    titre: string;
    graphiques: Graphique[];
  },
): Diapositive {
  const graphiques = champs.graphiques ?? [];
  const disposition =
    champs.disposition ??
    (graphiques[0]?.composition === "petits_multiples"
      ? "pleine_largeur"
      : (champs.encadres?.length ?? 0) > 0
        ? "graphique_encadres"
        : graphiques.length >= 2
          ? "deux_graphiques"
          : champs.commentaire
            ? "graphique_commentaire"
            : "graphique");
  return {
    gabarit: "preuve",
    chemin,
    sous_titre: null,
    commentaire: null,
    cle: false,
    annexe: false,
    polarite: "HIGHER_IS_BETTER",
    mesure: null,
    disposition,
    ...champs,
  };
}

const VILLES = [
  "Lyon",
  "Paris",
  "Marseille",
  "Toulouse",
  "Bordeaux",
  "Lille",
  "Nantes",
  "Clermont-Ferrand",
];
const REGIONS = ["Île-de-France", "Auvergne-Rhône-Alpes", "Sud-Est", "Ouest", "Nord"];

const CA_MAGASIN = [
  1.21,
  1.18,
  1.26,
  1.31,
  1.35,
  1.4,
  1.29,
  null,
  1.33,
  1.38,
  1.47,
  1.72,
  1.24,
  1.22,
  1.36,
  1.42,
  1.47,
  1.53,
  1.44,
  1.39,
  1.51,
].map((v) => (v === null ? null : Math.round(v * 1_000_000)));
const CA_WEB = [
  0.31,
  0.3,
  0.33,
  0.35,
  0.36,
  0.38,
  0.37,
  null,
  0.39,
  0.42,
  0.48,
  0.61,
  0.41,
  0.4,
  0.45,
  0.47,
  0.5,
  0.53,
  0.52,
  0.5,
  0.56,
].map((v) => (v === null ? null : Math.round(v * 1_000_000)));
const CA_CLICK = [
  0.08,
  0.08,
  0.09,
  0.1,
  0.1,
  0.11,
  0.11,
  null,
  0.12,
  0.13,
  0.15,
  0.19,
  0.14,
  0.14,
  0.16,
  0.17,
  0.18,
  0.2,
  0.2,
  0.19,
  0.22,
].map((v) => (v === null ? null : Math.round(v * 1_000_000)));

const MAGASINS: string[][] = [
  ["Lyon Part-Dieu", "Auvergne-Rhône-Alpes", "2 184 300", "•••", "34,1 %"],
  ["Paris Opéra", "Île-de-France", "2 071 900", "•••", "29,8 %"],
  ["Marseille Prado", "Sud-Est", "1 652 400", "•••", "31,2 %"],
  ["Lyon Confluence", "Auvergne-Rhône-Alpes", "1 598 750", "•••", "33,6 %"],
  ["Paris Bercy Village", "Île-de-France", "1 487 200", "•••", "28,9 %"],
  ["Toulouse Capitole", "Sud-Est", "1 402 100", "•••", "30,4 %"],
  ["Bordeaux Sainte-Catherine", "Ouest", "1 356 800", "•••", "32,0 %"],
  ["Lille Grand Place", "Nord", "1 298 300", "•••", "27,5 %"],
  ["Nantes Commerce", "Ouest", "1 244 600", "•••", "31,8 %"],
  ["Nice Masséna", "Sud-Est", "1 190 450", "•••", "30,1 %"],
  ["Grenoble Victor-Hugo", "Auvergne-Rhône-Alpes", "1 102 900", "•••", "32,7 %"],
  ["Rennes République", "Ouest", "1 048 200", "•••", "31,4 %"],
  ["Strasbourg Kléber", "Nord", "998 700", "•••", "28,2 %"],
  ["Montpellier Comédie", "Sud-Est", "954 300", "•••", "29,6 %"],
  ["Clermont-Ferrand Jaude", "Auvergne-Rhône-Alpes", "902 100", "•••", "33,0 %"],
  ["Rouen Gros-Horloge", "Nord", "871 400", "•••", "27,9 %"],
  ["Tours Nationale", "Ouest", "846 900", "•••", "30,8 %"],
  ["Dijon Darcy", "Auvergne-Rhône-Alpes", "812 500", "•••", "31,9 %"],
];

/** Visites mensuelles du site, 60 mois, avec deux mois perdus par la mesure. */
const VISITES = mois([2021, 10], 60);
const VISITES_VALEURS = VISITES.map((_, i) =>
  i === 31 || i === 32
    ? null
    : Math.round(182_000 * (1 + i * 0.019) * (1 + 0.08 * Math.sin((i / 12) * 2 * Math.PI))),
);

const DIAPOSITIVES: Diapositive[] = [
  { gabarit: "couverture", chemin: "couverture", periode: "janvier 2026 à septembre 2026" },
  {
    gabarit: "sommaire",
    chemin: "sommaire",
    sections: ["Chiffre d'affaires", "Rentabilité", "Pilotage"],
  },
  { gabarit: "intercalaire", chemin: "sections[0]", titre: "Chiffre d'affaires" },
  preuve("sections[0].diapositives[0]", {
    titre: "Le chiffre d'affaires atteint 48,6 M€ sur les neuf premiers mois, en hausse de 7,2 %.",
    sous_titre: "Cumul de janvier à septembre 2026, tous canaux",
    commentaire:
      "La hausse vient pour moitié des magasins ouverts depuis plus de deux ans. Les ventes en ligne progressent plus vite que les magasins, mais pèsent encore moins d'un quart du total.",
    cle: true,
    mesure: "Chiffre d'affaires",
    graphiques: [
      graphique("sections[0].diapositives[0].graphiques[0]", "ca-cumule-2026", {
        composition: "chiffre_cle",
        encodage: { categorie: null, valeurs: ["ca"], serie: null, unites: { ca: "€" } },
        donnees: {
          libelle: "Chiffre d'affaires cumulé, janvier à septembre 2026",
          valeur: 48_612_400,
          format: "compact",
        },
      }),
    ],
  }),
  preuve("sections[0].diapositives[1]", {
    titre: "Le panier moyen gagne 1,90 € au troisième trimestre, la fréquentation reste stable.",
    sous_titre: "Troisième trimestre 2026, magasins et site",
    mesure: "Indicateurs du trimestre",
    graphiques: [
      graphique("sections[0].diapositives[1].graphiques[0]", "kpi-t3", {
        composition: "rangee_kpi",
        encodage: {
          categorie: null,
          valeurs: ["ca", "panier_moyen", "tickets", "taux_marge"],
          serie: null,
          unites: { ca: "€", panier_moyen: "€", tickets: null, taux_marge: "%" },
        },
        // Spec 87 : Python pose `format: "compact"` dès 100 000.
        donnees: [
          { libelle: "Chiffre d'affaires du trimestre", valeur: 16_904_200, format: "compact" },
          { libelle: "Panier moyen", valeur: 42.8 },
          { libelle: "Tickets de caisse", valeur: 394_870, format: "compact" },
          { libelle: "Taux de marge brute", valeur: 31.4 },
        ],
      }),
    ],
  }),
  preuve("sections[0].diapositives[2]", {
    titre: "Lyon dépasse Paris pour la première fois, avec 6,8 M€ sur neuf mois.",
    sous_titre: "Chiffre d'affaires par ville, janvier à septembre 2026",
    commentaire:
      "Les deux magasins lyonnais profitent de la rénovation de la Part-Dieu, rouverte en mars. Paris recule légèrement après la fermeture temporaire de Bercy Village en juillet.",
    cle: true,
    mesure: "Chiffre d'affaires",
    graphiques: [
      graphique("sections[0].diapositives[2].graphiques[0]", "ventes-par-ville", {
        composition: "barres",
        encodage: { categorie: "ville", valeurs: ["ca"], serie: null, unites: { ca: "€" } },
        mise_en_avant: "Lyon",
        donnees: {
          categories: VILLES,
          series: [
            {
              nom: "ca",
              valeurs: [
                6_812_400, 6_544_100, 5_127_900, 4_288_300, 3_912_700, 3_406_500, 3_102_800,
                1_874_200,
              ],
            },
          ],
        },
      }),
    ],
  }),
  preuve("sections[0].diapositives[3]", {
    titre:
      "Les ventes progressent dans les trois canaux depuis mars, le web plus vite que les magasins.",
    sous_titre: "Chiffre d'affaires mensuel par canal, janvier 2025 à septembre 2026",
    commentaire:
      "Août 2025 manque : la remontée des caisses a échoué ce mois-là. La courbe s'interrompt plutôt que de relier juillet à septembre.",
    mesure: "Chiffre d'affaires mensuel",
    graphiques: [
      graphique("sections[0].diapositives[3].graphiques[0]", "ca-mensuel-par-canal", {
        composition: "courbe",
        encodage: { categorie: "mois", valeurs: ["ca"], serie: "canal", unites: { ca: "€" } },
        donnees: {
          categories: MOIS,
          series: [
            { nom: "Magasins", valeurs: CA_MAGASIN },
            { nom: "Site web", valeurs: CA_WEB },
            { nom: "Click & collect", valeurs: CA_CLICK },
          ],
        },
      }),
    ],
  }),
  preuve("sections[0].diapositives[4]", {
    titre: "Le web pèse 27 % des ventes de l'Ouest, contre 18 % en moyenne.",
    sous_titre: "Chiffre d'affaires par région et par canal, janvier à septembre 2026",
    commentaire:
      "L'Ouest a ouvert le retrait en magasin dès 2024. Le Nord reste le plus dépendant des magasins.",
    mesure: "Chiffre d'affaires",
    graphiques: [
      graphique("sections[0].diapositives[4].graphiques[0]", "ca-region-canal", {
        composition: "barres_empilees",
        encodage: { categorie: "region", valeurs: ["ca"], serie: "canal", unites: { ca: "€" } },
        donnees: {
          categories: REGIONS,
          series: [
            { nom: "Magasins", valeurs: [10_412_000, 9_140_500, 7_281_300, 5_014_200, 4_480_900] },
            { nom: "Site web", valeurs: [2_402_100, 2_005_800, 1_712_400, 2_188_600, 712_300] },
            { nom: "Click & collect", valeurs: [612_300, 548_100, 402_700, 901_400, 197_600] },
          ],
        },
      }),
    ],
  }),
  { gabarit: "intercalaire", chemin: "sections[1]", titre: "Rentabilité" },
  preuve("sections[1].diapositives[0]", {
    titre: "La marge brute progresse dans quatre régions sur cinq, le Sud-Est en tête.",
    sous_titre: "Taux de marge brute par région, neuf mois 2025 et 2026",
    commentaire: "Le Sud-Est gagne 2,3 points grâce aux nouvelles conditions d'achat du frais.",
    mesure: "Taux de marge brute",
    graphiques: [
      graphique("sections[1].diapositives[0].graphiques[0]", "marge-region", {
        composition: "barres_groupees",
        encodage: {
          categorie: "region",
          valeurs: ["marge_2025", "marge_2026"],
          serie: null,
          unites: { marge_2025: "%", marge_2026: "%" },
        },
        mise_en_avant: "Sud-Est",
        donnees: {
          categories: REGIONS,
          series: [
            { nom: "2025", valeurs: [28.4, 31.2, 28.1, 30.6, 27.9] },
            { nom: "2026", valeurs: [29.1, 32.4, 30.4, 31.5, 27.6] },
          ],
        },
      }),
    ],
  }),
  preuve("sections[1].diapositives[1]", {
    titre: "L'alimentaire explique les deux tiers de la hausse de marge, le textile la freine.",
    sous_titre: "Contribution de chaque rayon à l'écart de marge brute, 2026 contre 2025",
    commentaire:
      "Le textile perd 310 k€ de marge : les soldes d'été ont commencé deux semaines plus tôt que l'an dernier.",
    mesure: "Contribution à l'écart de marge",
    graphiques: [
      graphique("sections[1].diapositives[1].graphiques[0]", "pourquoi-marge-rayon", {
        composition: "contributions",
        candidates: ["contributions", "tableau"],
        encodage: {
          categorie: "rayon",
          valeurs: ["contribution"],
          serie: null,
          unites: { contribution: "€" },
        },
        donnees: {
          categories: [
            "Alimentaire",
            "Hygiène et beauté",
            "Maison",
            "Électroménager",
            "Jardin",
            "Textile",
          ],
          series: [
            {
              nom: "contribution",
              valeurs: [1_284_000, 402_500, 188_300, 52_100, -96_400, -310_200],
            },
          ],
        },
      }),
    ],
  }),
  preuve("sections[1].diapositives[2]", {
    titre: "Lyon gagne sur le panier moyen, Marseille sur la fréquentation.",
    sous_titre: "Panier moyen et tickets par ville, troisième trimestre 2026",
    commentaire:
      "À Lyon, le panier moyen dépasse 48 € depuis la rénovation. Marseille attire plus de clients mais chacun dépense moins : 36,20 € en moyenne.",
    graphiques: [
      graphique("sections[1].diapositives[2].graphiques[0]", "panier-par-ville", {
        composition: "barres",
        encodage: {
          categorie: "ville",
          valeurs: ["panier_moyen"],
          serie: null,
          unites: { panier_moyen: "€" },
        },
        mise_en_avant: "Lyon",
        donnees: {
          categories: VILLES.slice(0, 6),
          series: [{ nom: "Panier moyen", valeurs: [48.3, 45.1, 36.2, 41.7, 43.9, 39.4] }],
        },
      }),
      graphique("sections[1].diapositives[2].graphiques[1]", "tickets-par-ville", {
        composition: "barres",
        encodage: {
          categorie: "ville",
          valeurs: ["tickets"],
          serie: null,
          unites: { tickets: null },
        },
        mise_en_avant: "Marseille",
        donnees: {
          categories: VILLES.slice(0, 6),
          series: [{ nom: "Tickets", valeurs: [47_120, 48_960, 52_380, 34_210, 30_040, 28_770] }],
        },
      }),
    ],
  }),
  preuve("sections[1].diapositives[3]", {
    titre: "Douze magasins font 40 % du chiffre d'affaires.",
    sous_titre: "Magasins classés par chiffre d'affaires, janvier à septembre 2026",
    mesure: "Chiffre d'affaires",
    graphiques: [
      graphique("sections[1].diapositives[3].graphiques[0]", "classement-magasins", {
        composition: "tableau",
        candidates: ["tableau"],
        donnees: {
          colonnes: ["Magasin", "Région", "Chiffre d'affaires (€)", "Responsable", "Taux de marge"],
          lignes: MAGASINS,
          restantes: 24,
        },
      }),
    ],
  }),
  // Spec 57 : indicateur et tendance, barres et courbe, cascade, réalisé et objectif.
  ...PILOTAGE(),
  // Spec 76 : anneau, barres classées et étiquette de part, aire.
  ...SPEC_76(),
  // Spec 77 : pente, carte de chaleur, petits multiples, nuage, transformation et répétition.
  ...SPEC_77(),
  // Spec 78 : les cinq gabarits narratifs, chacun dans son support au format 2.
  ...SPEC_78(),
  // Spec 113 : les formes des analyses statistiques.
  ...SPEC_113(),
  {
    gabarit: "conclusion",
    chemin: "conclusion",
    actions: [
      "Étendre à Marseille l'offre de panier familial testée à Lyon depuis avril.",
      "Avancer la commande textile d'automne de deux semaines pour éviter la rupture de septembre.",
      "Ouvrir le retrait en magasin dans le Nord avant les fêtes, sur le modèle de l'Ouest.",
      "Réparer la remontée des caisses pour ne plus perdre un mois de données.",
    ],
  },
  { gabarit: "intercalaire", chemin: "annexes", titre: "Annexes" },
  preuve("sections[0].diapositives[5]", {
    titre: "Les visites du site ont doublé en cinq ans, avec un pic chaque décembre.",
    sous_titre: "Visites mensuelles du site, octobre 2021 à septembre 2026",
    annexe: true,
    mesure: "Visites",
    graphiques: [
      graphique("sections[0].diapositives[5].graphiques[0]", "visites-site", {
        composition: "courbe",
        encodage: {
          categorie: "mois",
          valeurs: ["visites"],
          serie: null,
          unites: { visites: null },
        },
        donnees: { categories: VISITES, series: [{ nom: "Visites", valeurs: VISITES_VALEURS }] },
      }),
    ],
  }),
  // Cas limites de la spec 55 (MAX_CATEGORIES, MAX_CATEGORIES_GROUPEES, MAX_SERIES), en annexe.
  ...CAS_LIMITES(),
];

/**
 * Spec 57, dans la forme que `lire_support` rendra : écarts, évolutions, taux d'atteinte et
 * totaux de cascade calculés à la main (le web ne calcule rien), cohérents entre eux.
 */
/** Encodage d'une cascade tel que le serveur le rend : l'unité est celle de `contribution`. */
function encodageCascade(categorie: string): Encodage {
  return {
    categorie,
    valeurs: ["contribution", "valeur_a", "valeur_b"],
    serie: null,
    unites: { contribution: "€", valeur_a: "€", valeur_b: "€" },
  };
}

function PILOTAGE(): Diapositive[] {
  const douzeMois = mois([2025, 10], 12);
  const ca = [
    1_302_400, 1_356_900, 1_688_200, 1_224_100, 1_198_700, 1_341_500, 1_402_900, 1_455_300,
    1_503_800, 1_431_600, 1_393_800, 1_512_400,
  ];
  const marge = [30.8, 31.1, 29.4, 31.6, 31.9, 32.2, 32.0, 31.7, 32.4, 31.2, 30.9, 31.8];
  const delai = [3.9, 3.8, 4.4, 3.7, 3.6, 3.5, 3.4, null, 3.3, 3.2, 3.1, 2.8];
  const retours = [6.1, 6.0, 7.4, 6.6, 6.2, 5.9, 5.8, 5.9, 5.6, 5.5, 5.7, 5.9];
  const reclamations = [412, 398, 520, 436, 401, 388, 371, 365, 342, 330, 318, 296];
  const regions = [
    "Île-de-France",
    "Auvergne-Rhône-Alpes",
    "Sud-Est",
    "Ouest",
    "Nord",
    "Grand Est",
  ];
  const kpi = (
    chemin: string,
    analyse: string,
    colonne: string,
    unite: string | null,
    champs: {
      libelle: string;
      valeur: number;
      precedente: number | null;
      ecart: number | null;
      evolution_pct: number | null;
      valeurs: (number | null)[];
    },
  ) =>
    graphique(chemin, analyse, {
      composition: "kpi_tendance",
      candidates: ["courbe", "barres", "kpi_tendance", "tableau"],
      choisie_par: "modele",
      encodage: {
        categorie: "mois",
        valeurs: [colonne],
        serie: null,
        unites: { [colonne]: unite },
      },
      donnees: { ...champs, periode: douzeMois.at(-1) ?? null, categories: douzeMois },
    });
  const cascadeLogistique = (
    k: number,
    analyse: string,
    libelle: string,
    [depart, arrivee]: [number, number],
    etapes: number[],
  ) =>
    graphique(`sections[2].diapositives[6].graphiques[${k}]`, analyse, {
      composition: "cascade",
      libelle,
      candidates: ["cascade", "contributions", "tableau"],
      encodage: encodageCascade("poste"),
      donnees: {
        depart: { libelle: "2025", valeur: depart },
        etapes: ["Transport", "Entrepôts", "Emballages", "Retours"].map((categorie, i) => ({
          categorie,
          valeur: etapes[i] ?? null,
        })),
        arrivee: { libelle: "2026", valeur: arrivee },
      },
    });

  const cascadeVilles = (
    chemin: string,
    analyse: string,
    [depart, arrivee]: [number, number],
    etapes: number[],
  ) =>
    graphique(chemin, analyse, {
      composition: "cascade",
      candidates: ["cascade", "contributions", "tableau"],
      encodage: encodageCascade("ville"),
      donnees: {
        depart: { libelle: "mai 2026", valeur: depart },
        etapes: ["Paris", "Lyon", "Nice", "Nantes", "Rennes", "Lille"].map((categorie, i) => ({
          categorie,
          valeur: etapes[i] ?? null,
        })),
        arrivee: { libelle: "juin 2026", valeur: arrivee },
      },
    });

  return [
    { gabarit: "intercalaire", chemin: "sections[2]", titre: "Pilotage" },
    preuve("sections[2].diapositives[0]", {
      titre: "Septembre 2026 est le meilleur mois depuis décembre, à 1,51 M€.",
      sous_titre: "Chiffre d'affaires mensuel, octobre 2025 à septembre 2026",
      commentaire:
        "Le chiffre d'affaires gagne 118 600 € sur août, porté par la rentrée scolaire et la réouverture de la Part-Dieu.",
      cle: true,
      mesure: "Chiffre d'affaires mensuel",
      graphiques: [
        kpi("sections[2].diapositives[0].graphiques[0]", "ca-mensuel", "ca", "€", {
          libelle: "Chiffre d'affaires du mois",
          valeur: 1_512_400,
          precedente: 1_393_800,
          ecart: 118_600,
          evolution_pct: 8.51,
          valeurs: ca,
        }),
      ],
    }),
    preuve("sections[2].diapositives[1]", {
      titre: "Le délai de livraison passe sous trois jours pour la première fois.",
      sous_titre: "Délai moyen entre la commande et la livraison, en jours",
      polarite: "LOWER_IS_BETTER",
      mesure: "Délai de livraison",
      graphiques: [
        kpi("sections[2].diapositives[1].graphiques[0]", "delai-livraison", "delai", "jours", {
          libelle: "Délai moyen de livraison",
          valeur: 2.8,
          precedente: 3.1,
          ecart: -0.3,
          evolution_pct: -9.68,
          valeurs: delai,
        }),
      ],
    }),
    preuve("sections[2].diapositives[2]", {
      titre: "Le chiffre d'affaires culmine en décembre, la marge y fléchit.",
      sous_titre:
        "Chiffre d'affaires et taux de marge brute par mois, octobre 2025 à septembre 2026",
      commentaire:
        "Les promotions de fin d'année font le volume mais coûtent 1,7 point de marge sur novembre. Les deux mesures n'ont pas la même échelle : chacune a son axe.",
      mesure: "Chiffre d'affaires et marge",
      graphiques: [
        graphique("sections[2].diapositives[2].graphiques[0]", "ca-et-marge", {
          composition: "barres_courbe",
          encodage: {
            categorie: "mois",
            valeurs: ["ca", "taux_marge"],
            serie: null,
            unites: { ca: "€", taux_marge: "%" },
          },
          donnees: {
            categories: douzeMois,
            series: [
              { nom: "Chiffre d'affaires", valeurs: ca },
              { nom: "Taux de marge brute", valeurs: marge },
            ],
          },
        }),
      ],
    }),
    preuve("sections[2].diapositives[3]", {
      titre: "La marge brute gagne 1,52 M€, l'alimentaire en apporte 1,28 M€.",
      sous_titre: "Marge brute, neuf mois 2025 et 2026, écart expliqué par rayon",
      commentaire:
        "Le textile et le jardin reculent : les soldes d'été ont commencé deux semaines plus tôt et le printemps a été pluvieux.",
      mesure: "Marge brute",
      graphiques: [
        graphique("sections[2].diapositives[3].graphiques[0]", "pourquoi-marge-brute", {
          composition: "cascade",
          candidates: ["cascade", "contributions", "tableau"],
          encodage: encodageCascade("rayon"),
          donnees: {
            depart: { libelle: "Neuf mois 2025", valeur: 14_820_000 },
            etapes: [
              { categorie: "Alimentaire", valeur: 1_284_000 },
              { categorie: "Hygiène et beauté", valeur: 402_500 },
              { categorie: "Maison", valeur: 188_300 },
              { categorie: "Électroménager", valeur: 52_100 },
              { categorie: "Jardin", valeur: -96_400 },
              { categorie: "Textile", valeur: -310_200 },
            ],
            arrivee: { libelle: "Neuf mois 2026", valeur: 16_340_300 },
          },
        }),
      ],
    }),
    preuve("sections[2].diapositives[4]", {
      titre:
        "Quatre régions sur six dépassent leur objectif ; le Nord et le Sud-Est restent en deçà.",
      sous_titre: "Chiffre d'affaires réalisé et objectif par région, janvier à septembre 2026",
      cle: true,
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[2].diapositives[4].graphiques[0]", "ca-objectif-region", {
          composition: "realise_objectif",
          candidates: ["realise_objectif", "barres_groupees", "tableau"],
          encodage: {
            categorie: "region",
            valeurs: ["ca", "objectif_ca"],
            serie: null,
            unites: { ca: "€", objectif_ca: "€" },
            objectif: "objectif_ca",
          },
          donnees: {
            categories: regions,
            realise: [12_900_000, 11_700_000, 9_400_000, 8_100_000, 5_400_000, 4_600_000],
            objectif: [12_500_000, 11_200_000, 9_800_000, 7_900_000, 5_900_000, 4_500_000],
            atteinte_pct: [103.2, 104.5, 95.9, 102.5, 91.5, 102.2],
          },
        }),
      ],
    }),
    preuve("sections[2].diapositives[5]", {
      titre: "Le trimestre atteint 96,6 % de son objectif de chiffre d'affaires.",
      sous_titre: "Troisième trimestre 2026, tous canaux",
      commentaire: "Il manque 596 k€, soit moins de deux semaines de ventes en septembre.",
      mesure: "Chiffre d'affaires du trimestre",
      graphiques: [
        graphique("sections[2].diapositives[5].graphiques[0]", "ca-objectif-t3", {
          composition: "realise_objectif",
          candidates: ["realise_objectif", "tableau"],
          encodage: {
            categorie: null,
            valeurs: ["ca", "objectif_ca"],
            serie: null,
            unites: { ca: "€", objectif_ca: "€" },
            objectif: "objectif_ca",
          },
          donnees: {
            categories: ["Chiffre d'affaires du trimestre"],
            realise: [16_904_200],
            objectif: [17_500_000],
            atteinte_pct: [96.6],
          },
        }),
      ],
    }),
    preuve("sections[2].diapositives[6]", {
      titre: "Les coûts logistiques baissent dans les deux réseaux, le transport en tête.",
      sous_titre: "Coûts logistiques 2025 et 2026, écart expliqué par poste",
      commentaire:
        "Deux cascades côte à côte, total d'arrivée sous le départ : une baisse de coût est favorable.",
      polarite: "LOWER_IS_BETTER",
      mesure: "Coûts logistiques",
      graphiques: [
        cascadeLogistique(
          0,
          "pourquoi-logistique-nord-est",
          "Réseau Nord et Est",
          [2_140_000, 2_019_000],
          [-186_000, 48_500, -21_300, 37_800],
        ),
        cascadeLogistique(
          1,
          "pourquoi-logistique-ouest-sud",
          "Réseau Ouest et Sud",
          [2_060_000, 1_887_700],
          [-226_000, 47_500, -17_200, 23_400],
        ),
      ],
    }),
    preuve("sections[2].diapositives[7]", {
      titre: "Les réclamations reculent, les retours remontent depuis l'été.",
      sous_titre: "Qualité de service, octobre 2025 à septembre 2026",
      commentaire:
        "Deux indicateurs côte à côte, à demi-largeur : le chiffre passe en taille réduite.",
      polarite: "LOWER_IS_BETTER",
      graphiques: [
        kpi("sections[2].diapositives[7].graphiques[0]", "taux-retour", "taux_retour", "%", {
          libelle: "Taux de retour",
          valeur: 5.9,
          precedente: 5.7,
          ecart: 0.2,
          evolution_pct: 3.51,
          valeurs: retours,
        }),
        kpi("sections[2].diapositives[7].graphiques[1]", "reclamations", "reclamations", null, {
          libelle: "Réclamations clients",
          valeur: 296,
          precedente: 318,
          ecart: -22,
          evolution_pct: -6.92,
          valeurs: reclamations,
        }),
      ],
    }),
    preuve("sections[2].diapositives[8]", {
      titre: "Paris porte la hausse de juin, 267 € sur 459.",
      sous_titre: "Chiffre d'affaires, mai et juin 2026, écart expliqué par ville",
      commentaire:
        "Totaux proches : l'axe est coupé pour que les étapes se lisent, et la mention le dit sous l'en-tête.",
      mesure: "Chiffre d'affaires",
      graphiques: [
        cascadeVilles(
          "sections[2].diapositives[8].graphiques[0]",
          "ecart-juin",
          [9_414, 9_873],
          [267, 97, 72, -66, 53, 36],
        ),
      ],
    }),
    preuve("sections[2].diapositives[9]", {
      titre: "Les coûts reculent de 459 € en juin, Paris en tête.",
      sous_titre: "Coûts d'emballage, mai et juin 2026, écart expliqué par ville",
      commentaire:
        "Cascade descendante, totaux proches : le total d'arrivée est sous le départ, une baisse de coût est favorable.",
      polarite: "LOWER_IS_BETTER",
      mesure: "Coûts d'emballage",
      graphiques: [
        cascadeVilles(
          "sections[2].diapositives[9].graphiques[0]",
          "ecart-couts-juin",
          [9_873, 9_414],
          [-267, -97, -72, 66, -53, -36],
        ),
      ],
    }),
  ];
}

/**
 * Spec 77 : les quatre compositions nouvelles, un `top_n` (une ligne « Autres ») et une
 * diapositive répétée par région (une diapositive par modalité, `modalite` en surtitre), dans la
 * forme que `lire_support` rend. Chiffres inventés mais cohérents.
 */
function SPEC_77(): Diapositive[] {
  const trois = ["Île-de-France", "Auvergne-Rhône-Alpes", "Sud-Est"];
  const periodes = mois([2026, 1], 6);
  const canaux = ["Magasin", "Web", "Click and collect"];
  const regions = ["Île-de-France", "Auvergne-Rhône-Alpes", "Sud-Est", "Ouest"];
  const evolution = [
    [2_400, 2_520, 2_610, 2_580, 2_740, 2_900],
    [1_900, 1_870, 1_960, 2_050, 2_010, 2_150],
    [1_300, 1_250, 1_380, 1_320, 1_450, 1_500],
    [820, 880, 860, 940, 1_010, 980],
  ];
  const villes = ["Lyon", "Paris", "Marseille", "Toulouse", "Bordeaux", "Lille", "Nantes", "Nice"];
  const villesCa = [4_200, 5_100, 3_300, 2_700, 2_400, 2_100, 1_800, 1_500];
  const villesMarge = [14.2, 11.8, 12.5, 15.3, 13.1, 9.8, 12.9, 10.4];
  const cinq = ["Lyon", "Paris", "Marseille", "Toulouse", "Bordeaux", "Autres"];
  const parRegion = (rang: number) =>
    preuve("sections[4].diapositives[5]", {
      titre: "Le chiffre d'affaires progresse dans chaque région.",
      sous_titre: "Chiffre d'affaires mensuel, une diapositive par région",
      mesure: "Chiffre d'affaires",
      modalite: regions[rang],
      repetition: rang,
      graphiques: [
        graphique("sections[4].diapositives[5].graphiques[0]", "ca-par-region-mois", {
          composition: "courbe",
          candidates: ["courbe", "barres", "tableau"],
          encodage: {
            categorie: "mois",
            valeurs: ["ca"],
            serie: null,
            unites: { ca: "k€" },
          },
          donnees: {
            categories: periodes,
            series: [{ nom: "Chiffre d'affaires", valeurs: evolution[rang] ?? [] }],
          },
        }),
      ],
    });
  return [
    { gabarit: "intercalaire", chemin: "sections[4]", titre: "Transformations et répétition" },
    preuve("sections[4].diapositives[0]", {
      titre: "L'Île-de-France creuse l'écart sur ses voisines entre janvier et juin.",
      sous_titre: "Chiffre d'affaires, janvier et juin 2026",
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[4].diapositives[0].graphiques[0]", "ca-janvier-juin", {
          composition: "pente",
          candidates: ["courbe", "tableau", "pente"],
          encodage: {
            categorie: "mois",
            valeurs: ["ca"],
            serie: "region",
            unites: { ca: "k€" },
          },
          mise_en_avant: "Île-de-France",
          donnees: {
            debut: "2026-01",
            fin: "2026-06",
            lignes: [
              { categorie: trois[0] ?? "", debut: 2_400, fin: 2_900 },
              { categorie: trois[1] ?? "", debut: 1_900, fin: 2_150 },
              { categorie: trois[2] ?? "", debut: 1_300, fin: 1_500 },
            ],
          },
        }),
      ],
    }),
    preuve("sections[4].diapositives[1]", {
      titre: "Le web tient le trimestre, le magasin décroche en mars.",
      sous_titre: "Chiffre d'affaires par mois et par canal (une case vide : pas de vente)",
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[4].diapositives[1].graphiques[0]", "ca-canal-mois", {
          composition: "carte_chaleur",
          candidates: ["courbe", "tableau", "carte_chaleur"],
          encodage: {
            categorie: "mois",
            valeurs: ["ca"],
            serie: "canal",
            unites: { ca: "k€" },
          },
          donnees: {
            lignes: periodes.slice(0, 4),
            colonnes: canaux,
            valeurs: [
              [3_100, 1_450, 380],
              [2_900, 1_620, 410],
              [2_100, 1_900, null],
              [2_650, 2_050, 520],
            ],
            min: 380,
            max: 3_100,
          },
        }),
      ],
    }),
    preuve("sections[4].diapositives[2]", {
      titre: "Les quatre régions progressent, à des rythmes très différents.",
      sous_titre: "Chiffre d'affaires mensuel, même échelle pour toutes les régions",
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[4].diapositives[2].graphiques[0]", "ca-region-mois", {
          composition: "petits_multiples",
          candidates: ["courbe", "tableau", "petits_multiples"],
          encodage: {
            categorie: "mois",
            valeurs: ["ca"],
            serie: "region",
            unites: { ca: "k€" },
          },
          donnees: {
            categories: periodes,
            panneaux: regions.map((nom, i) => ({ nom, valeurs: evolution[i] ?? [] })),
            min: 820,
            max: 2_900,
          },
        }),
      ],
    }),
    preuve("sections[4].diapositives[3]", {
      titre: "Les villes les plus grandes ne sont pas les plus rentables.",
      sous_titre: "Chiffre d'affaires et marge par ville",
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[4].diapositives[3].graphiques[0]", "ca-marge-ville", {
          composition: "nuage",
          candidates: ["barres_courbe", "tableau", "nuage"],
          encodage: {
            categorie: "ville",
            valeurs: ["ca", "marge"],
            serie: null,
            unites: { ca: "k€", marge: "%" },
          },
          donnees: {
            points: villes.map((libelle, i) => ({
              libelle,
              x: villesCa[i] ?? null,
              y: villesMarge[i] ?? null,
            })),
            axes: { x: "Chiffre d'affaires", y: "Marge" },
          },
        }),
      ],
    }),
    preuve("sections[4].diapositives[4]", {
      titre: "Cinq villes font les trois quarts du chiffre d'affaires.",
      sous_titre: "Les cinq premières villes, le reste regroupé",
      mesure: "Chiffre d'affaires",
      graphiques: [
        {
          ...graphique("sections[4].diapositives[4].graphiques[0]", "ca-par-ville", {
            composition: "barres",
            candidates: ["barres", "barres_classees", "anneau", "tableau"],
            encodage: {
              categorie: "ville",
              valeurs: ["ca"],
              serie: null,
              unites: { ca: "k€" },
            },
            donnees: {
              categories: cinq,
              series: [
                { nom: "Chiffre d'affaires", valeurs: [4_200, 5_100, 3_300, 2_700, 2_400, 7_300] },
              ],
            },
          }),
          transformation: "top_n",
        },
      ],
    }),
    parRegion(0),
    parRegion(1),
  ];
}

/** Spec 113 : axe numérique, escalier, bande, repères, diagonale et intervalles. */
function SPEC_113(): Diapositive[] {
  const suivi = [0, 6, 12, 18, 24, 30, 36, 42, 48, 60, 72];
  const survie = [
    { nom: "Risque faible", valeurs: [100, 98.8, 95.9, 90.4, 85, 80.3, 78.2, 76, 69.7, 63, 56] },
    {
      nom: "Risque élevé",
      valeurs: [100, 96.4, 84.3, 70.3, 59, 48.4, 42.5, 38.4, 35.2, 30.8, 24.6],
    },
  ];
  const courbeDeSurvie = (rang: number, composition: "courbe" | "escalier", titre: string) =>
    preuve(`sections[6].diapositives[${rang}]`, {
      titre,
      sous_titre: "Survie sans récidive par groupe de risque, essai GBSG",
      mesure: "Survie sans récidive",
      graphiques: [
        graphique(`sections[6].diapositives[${rang}].graphiques[0]`, "survie-par-risque", {
          composition,
          candidates: ["courbe", "escalier", "tableau"],
          etiquettes: "directes",
          encodage: {
            categorie: "mois",
            valeurs: ["risque_faible", "risque_eleve"],
            serie: null,
            unites: { risque_faible: "%", risque_eleve: "%" },
            reperes: ["seuil"],
          },
          donnees: {
            categories: suivi.map(String),
            series: survie,
            axe: { valeurs: suivi, libelle: "Suivi", unite: "mois" },
            reperes: [{ libelle: "Médiane", valeur: 50 }],
          },
        }),
      ],
    });
  const rapports: [string, number, number, number][] = [
    ["Âge (par 10 ans)", 1.039, 0.976, 1.107],
    ["Ménopause (oui / non)", 1.065, 0.905, 1.255],
    ["Taille 20-50 mm (réf. ≤ 20)", 1.426, 1.281, 1.587],
    ["Taille > 50 mm (réf. ≤ 20)", 1.899, 1.617, 2.231],
    ["Grade 3 (réf. 2)", 1.381, 1.227, 1.554],
    ["Ganglions atteints (par ganglion)", 1.076, 1.067, 1.085],
    ["Hormonothérapie (oui / non)", 0.881, 0.757, 1.026],
  ];
  const reelles = [8, 11, 18, 20, 26, 28, 38, 50, 57, 63, 77, 83, 89, 95, 109, 117, 137];
  const predites = [
    7.7, 16.6, 26.1, 20.6, 31.9, 31.1, 26.1, 62.6, 79.9, 96.8, 119.1, 112.4, 105.5, 88.4, 104.6,
    121.3, 112.7,
  ];
  return [
    { gabarit: "intercalaire", chemin: "sections[6]", titre: "Analyses statistiques" },
    courbeDeSurvie(
      0,
      "courbe",
      "À cinq ans, le groupe à risque élevé a deux fois moins de survie.",
    ),
    courbeDeSurvie(
      1,
      "escalier",
      "La même survie en escalier : chaque valeur tient jusqu'à la suivante.",
    ),
    preuve("sections[6].diapositives[2]", {
      titre: "La taille de la tumeur et le grade augmentent le risque, pas l'âge.",
      sous_titre: "Rapports de risque ajustés et intervalles à 95 %, cohorte de Rotterdam",
      mesure: "Rapport de risque",
      graphiques: [
        graphique("sections[6].diapositives[2].graphiques[0]", "cox-rotterdam", {
          composition: "intervalles",
          candidates: ["intervalles", "barres", "barres_classees", "tableau"],
          encodage: {
            categorie: "variable",
            valeurs: ["rapport_de_risque"],
            serie: null,
            unites: { rapport_de_risque: null },
            bornes: { rapport_de_risque: ["ic95_bas", "ic95_haut"] },
            decimales: { rapport_de_risque: 2, ic95_bas: 2, ic95_haut: 2 },
          },
          donnees: {
            lignes: rapports.map(([categorie, valeur, bas, haut]) => ({
              categorie,
              valeur,
              bas,
              haut,
            })),
            repere: { libelle: "sans effet", valeur: 1 },
          },
        }),
      ],
    }),
    preuve("sections[6].diapositives[3]", {
      titre: "La consommation prévue remonte en décembre, entre 57 et 69 GW.",
      sous_titre: "Consommation moyenne, observée puis prévue, intervalle à 95 %",
      mesure: "Consommation",
      graphiques: [
        graphique("sections[6].diapositives[3].graphiques[0]", "prevision-hiver", {
          composition: "courbe",
          candidates: ["courbe", "tableau"],
          etiquettes: "directes",
          encodage: {
            categorie: "mois",
            valeurs: ["observee", "prevision"],
            serie: null,
            unites: { observee: "GW", prevision: "GW" },
            bornes: { prevision: ["prevision_bas", "prevision_haut"] },
          },
          donnees: {
            categories: mois([2026, 1], 12),
            series: [
              {
                nom: "Observée",
                valeurs: [66, 62, 55, 48, 43, 42, 43, 40, 43, 47, null, null],
              },
              {
                nom: "Prévision",
                valeurs: [null, null, null, null, null, null, null, null, null, 47, 56, 63],
              },
            ],
            bandes: [
              {
                serie: 1,
                bas: [null, null, null, null, null, null, null, null, null, 47, 52, 57],
                haut: [null, null, null, null, null, null, null, null, null, 47, 60, 69],
              },
            ],
          },
        }),
      ],
    }),
    preuve("sections[6].diapositives[4]", {
      titre: "Le modèle est fiable près de la panne, trop optimiste à mi-vie.",
      sous_titre: "Durée de vie restante prédite et réelle, moteurs de test FD001",
      mesure: "Durée de vie restante",
      graphiques: [
        graphique("sections[6].diapositives[4].graphiques[0]", "rul-predite-reelle", {
          composition: "nuage",
          candidates: ["nuage", "tableau"],
          encodage: {
            categorie: "moteur_id",
            valeurs: ["rul_reel", "rul_predite"],
            serie: null,
            unites: { rul_reel: "cycles", rul_predite: "cycles" },
          },
          donnees: {
            points: reelles.map((x, i) => ({
              libelle: `Moteur ${i + 1}`,
              x,
              y: predites[i] ?? null,
            })),
            axes: { x: "RUL réelle", y: "RUL prédite" },
            diagonale: "prédit = observé",
          },
        }),
      ],
    }),
  ];
}

function SPEC_78(): Diapositive[] {
  const chiffre = (chemin: string, nom: string, valeur: number) =>
    graphique(chemin, nom, {
      composition: "chiffre_cle",
      candidates: ["chiffre_cle", "tableau"],
      encodage: { categorie: null, valeurs: ["montant"], serie: null, unites: { montant: "€" } },
      donnees: { libelle: nom, valeur },
    });
  const pente = (chemin: string, nom: string, debut: number, fin: number) =>
    graphique(chemin, nom, {
      composition: "pente",
      candidates: ["pente", "tableau"],
      encodage: {
        categorie: "mois",
        valeurs: ["montant"],
        serie: "zone",
        unites: { montant: "€" },
      },
      donnees: {
        debut: "2026-03",
        fin: "2026-04",
        lignes: [
          { categorie: nom, debut, fin },
          { categorie: "Autres", debut: debut - 120, fin: fin - 80 },
        ],
      },
    });
  return [
    {
      gabarit: "intercalaire",
      chemin: "sections[5]",
      titre: "Gabarits narratifs",
    },
    {
      gabarit: "synthese",
      chemin: "sections[5].diapositives[0]",
      titre: "Le réseau tient ses ventes, le dernier mois remonte.",
      sous_titre: null,
      commentaire: null,
      cle: true,
      annexe: false,
      polarite: "HIGHER_IS_BETTER",
      mesure: "Chiffre d'affaires",
      disposition: "rangee",
      graphiques: [],
      encadres: [
        {
          analyse: "par-zone",
          colonne: "montant",
          ligne: 1,
          valeur: 3_200,
          libelle: "Montant, Nord",
        },
        {
          analyse: "par-zone",
          colonne: "montant",
          ligne: 2,
          valeur: 2_422,
          libelle: "Montant, Sud",
        },
        {
          analyse: "par-zone",
          colonne: "montant",
          ligne: 3,
          valeur: 1_673,
          libelle: "Montant, Est",
        },
      ],
      points: ["Le Nord mène le réseau", "Le dernier mois remonte"],
    },
    {
      gabarit: "chiffre_heros",
      chemin: "sections[5].diapositives[1]",
      titre: "Le dernier mois remonte à 2 089 €.",
      sous_titre: null,
      commentaire: null,
      cle: false,
      annexe: false,
      polarite: "HIGHER_IS_BETTER",
      mesure: "Chiffre d'affaires",
      disposition: "heros",
      graphiques: [],
      heros: { valeur: 2_089, periode: "2026-04", ecart: 524, evolution_pct: 33.5 },
    },
    preuve("sections[5].diapositives[2]", {
      titre: "Le Nord mène les zones avec 3 200 €.",
      sous_titre: null,
      commentaire: "Le Nord tire le réseau.",
      mesure: "Chiffre d'affaires",
      disposition: "graphique_encadres",
      graphiques: [chiffre("sections[5].diapositives[2].graphiques[0]", "Montant total", 7_295)],
      encadres: [
        {
          analyse: "par-zone",
          colonne: "montant",
          ligne: 1,
          valeur: 3_200,
          libelle: "Montant, Nord",
        },
      ],
    }),
    {
      gabarit: "comparaison",
      chemin: "sections[5].diapositives[3]",
      titre: "Le Nord pèse moitié moins que le réseau.",
      sous_titre: null,
      commentaire: null,
      cle: false,
      annexe: false,
      polarite: "HIGHER_IS_BETTER",
      mesure: "Chiffre d'affaires",
      disposition: "deux_graphiques",
      graphiques: [
        pente("sections[5].diapositives[3].graphiques[0]", "Réseau", 1_565, 2_089),
        pente("sections[5].diapositives[3].graphiques[1]", "Nord", 711, 893),
      ],
      echelle: { min: 0, max: 2_500 },
    },
    {
      gabarit: "recommandation",
      chemin: "sections[5].diapositives[4]",
      titre: "Deux leviers pour le trimestre.",
      sous_titre: null,
      commentaire: null,
      cle: false,
      annexe: false,
      polarite: "HIGHER_IS_BETTER",
      mesure: "Chiffre d'affaires",
      disposition: "actions_leviers",
      graphiques: [],
      points: ["Renforcer le Nord", "Relancer l'Est"],
      encadres: [
        {
          analyse: "par-zone",
          colonne: "montant",
          ligne: 1,
          valeur: 3_200,
          libelle: "Montant, Nord",
        },
        {
          analyse: "par-zone",
          colonne: "montant",
          ligne: 3,
          valeur: 1_673,
          libelle: "Montant, Est",
        },
      ],
    },
    // Spec 87 : un grand nombre (format compact décidé par Python) dans une synthèse à quatre
    // chiffres, et une analyse d'une ligne à trois mesures en `rangee_kpi`, libellés de Python.
    {
      gabarit: "synthese",
      chemin: "sections[5].diapositives[5]",
      titre: "Le chiffre d'affaires dépasse 16 millions d'euros sur l'année.",
      sous_titre: "Exercice 2025, magasins et site",
      commentaire: null,
      cle: false,
      annexe: false,
      polarite: "HIGHER_IS_BETTER",
      mesure: "Chiffre d'affaires",
      disposition: "rangee",
      graphiques: [],
      encadres: [
        {
          analyse: "kpi-annee",
          colonne: "ca_2025",
          ligne: 1,
          valeur: 16_904_200,
          libelle: "CA 2025",
          unite: "€",
          format: "compact",
        },
        {
          analyse: "kpi-annee",
          colonne: "ca_2024",
          ligne: 1,
          valeur: 15_377_900,
          libelle: "CA 2024",
          unite: "€",
          format: "compact",
        },
        {
          analyse: "kpi-annee",
          colonne: "evol_ca_pct",
          ligne: 1,
          valeur: 9.9,
          libelle: "Évolution du CA (%)",
          unite: "%",
        },
        {
          analyse: "kpi-annee",
          colonne: "nb_magasins",
          ligne: 1,
          valeur: 48,
          libelle: "Nombre de magasins",
        },
      ],
      points: [
        "Le site porte la moitié de la croissance",
        "Les magasins du Nord restent sous leur objectif",
      ],
    },
    preuve("sections[5].diapositives[6]", {
      titre: "Le CA progresse de 9,9 % en un an.",
      mesure: "Chiffre d'affaires",
      disposition: "graphique",
      graphiques: [
        graphique("sections[5].diapositives[6].graphiques[0]", "ca-deux-annees", {
          composition: "rangee_kpi",
          candidates: ["rangee_kpi", "tableau"],
          encodage: {
            categorie: null,
            valeurs: ["ca_2024", "ca_2025", "evol_ca_pct"],
            serie: null,
            unites: { ca_2024: "€", ca_2025: "€", evol_ca_pct: "%" },
            libelles: {
              ca_2024: "CA 2024",
              ca_2025: "CA 2025",
              evol_ca_pct: "Évolution du CA (%)",
            },
          },
          donnees: [
            { libelle: "CA 2024", valeur: 15_377_900, format: "compact" },
            { libelle: "CA 2025", valeur: 16_904_200, format: "compact" },
            { libelle: "Évolution du CA (%)", valeur: 9.9 },
          ],
        }),
      ],
    }),
  ];
}

function SPEC_76(): Diapositive[] {
  const regions = ["Île-de-France", "Auvergne-Rhône-Alpes", "Sud-Est", "Ouest", "Nord", "Autres"];
  const moisAire = mois([2025, 10], 6);
  const magasins = [
    "Lyon Part-Dieu",
    "Paris Opéra",
    "Marseille Prado",
    "Lille Grand Place",
    "Autres",
  ];
  return [
    { gabarit: "intercalaire", chemin: "sections[3]", titre: "Composition demandée" },
    preuve("sections[3].diapositives[0]", {
      titre: "L'Île-de-France porte près d'un quart des ventes du réseau.",
      sous_titre: "Part du chiffre d'affaires par région, six parts dont « Autres »",
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[3].diapositives[0].graphiques[0]", "ca-par-region", {
          composition: "anneau",
          candidates: ["barres", "barres_classees", "anneau", "tableau"],
          encodage: {
            categorie: "region",
            valeurs: ["ca"],
            serie: null,
            unites: { ca: "€" },
          },
          mise_en_avant: "Île-de-France",
          donnees: {
            categories: regions,
            series: [
              {
                nom: "Chiffre d'affaires",
                valeurs: [2_910_000, 2_490_000, 1_950_000, 1_600_000, 1_280_000, 2_050_000],
              },
            ],
            parts_pct: [23.7, 20.3, 15.9, 13.0, 10.4, 16.7],
          },
        }),
      ],
    }),
    preuve("sections[3].diapositives[1]", {
      titre: "Lyon Part-Dieu mène le classement des magasins.",
      sous_titre: "Chiffre d'affaires par magasin, part du total en étiquette",
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[3].diapositives[1].graphiques[0]", "classement-magasins-ca", {
          composition: "barres_classees",
          candidates: ["barres", "barres_classees", "anneau", "tableau"],
          encodage: {
            categorie: "magasin",
            valeurs: ["ca"],
            serie: null,
            unites: { ca: "€", part: "%" },
            etiquette: "part",
          },
          mise_en_avant: "Lyon Part-Dieu",
          donnees: {
            categories: magasins,
            series: [
              {
                nom: "Chiffre d'affaires",
                valeurs: [6_812_400, 6_544_100, 5_127_900, 3_406_500, 2_200_000],
              },
            ],
            etiquettes: [28.2, 27.1, 21.2, 14.1, 9.4],
          },
        }),
      ],
    }),
    preuve("sections[3].diapositives[2]", {
      titre: "Le chiffre d'affaires cumulé progresse sur tout le semestre.",
      sous_titre: "Chiffre d'affaires mensuel par canal, aires empilées",
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[3].diapositives[2].graphiques[0]", "ca-mensuel-aire", {
          composition: "aire",
          candidates: ["courbe", "barres_empilees", "aire", "tableau"],
          encodage: {
            categorie: "mois",
            valeurs: ["ca"],
            serie: "canal",
            unites: { ca: "€" },
          },
          donnees: {
            categories: moisAire,
            series: [
              {
                nom: "Magasins",
                valeurs: [1_240_000, 1_310_000, 1_420_000, 1_380_000, 1_460_000, 1_520_000],
              },
              { nom: "Site web", valeurs: [310_000, 340_000, 360_000, 390_000, 420_000, 450_000] },
            ],
          },
        }),
      ],
    }),
  ];
}

function CAS_LIMITES(): Diapositive[] {
  const rayons = [
    "Fruits et légumes",
    "Boucherie et volaille",
    "Poissonnerie",
    "Crèmerie et fromages à la coupe",
    "Boulangerie et viennoiserie",
    "Épicerie salée",
    "Épicerie sucrée",
    "Boissons sans alcool",
    "Vins et spiritueux",
    "Surgelés",
    "Hygiène",
    "Beauté et parfumerie",
    "Entretien de la maison",
    "Petit électroménager",
    "Gros électroménager",
    "Jardin et animalerie",
    "Bricolage",
    "Textile adulte",
    "Textile enfant",
    "Papeterie et rentrée scolaire",
  ];
  const evolutions = [
    8.4, 6.1, -2.3, 4.8, 3.9, 2.2, 1.7, 5.6, -4.1, 0.8, 2.9, 7.2, 1.1, -0.6, -6.8, 3.3, -1.9, -8.2,
    -3.4, 12.5,
  ];
  const mois = mois12();
  const regions = ["Nord et Est", "Ouest et Bretagne", "Sud-Ouest et Pyrénées", "Méditerranée"];
  const base = [3.1, 2.6, 2.2, 2.9];
  const groupees = regions.map((nom, r) => ({
    nom,
    valeurs: mois.map((_, m) =>
      Math.round((base[r] ?? 2) * (1 + 0.04 * Math.sin(m / 2 + r)) * 1_000_000),
    ),
  }));
  const canaux = [
    "Magasins de centre-ville",
    "Hypermarchés de périphérie",
    "Site web et application",
    "Retrait en magasin",
    "Livraison à domicile",
  ];
  const courbes = canaux.map((nom, c) => ({
    nom,
    valeurs: mois.map((_, m) => Math.round((40 - c * 7) * (1 + m * 0.012 * (c + 1)) * 10) / 10),
  }));
  return [
    preuve("sections[1].diapositives[4]", {
      titre: "Six rayons sur vingt reculent, le gros électroménager et le textile adulte en tête.",
      sous_titre: "Évolution du chiffre d'affaires par rayon, neuf mois 2026 contre 2025",
      commentaire:
        "Vingt catégories, le plafond de la règle : la papeterie porte la hausse avec la rentrée.",
      annexe: true,
      mesure: "Évolution du chiffre d'affaires",
      graphiques: [
        graphique("sections[1].diapositives[4].graphiques[0]", "evolution-par-rayon", {
          composition: "barres",
          encodage: {
            categorie: "rayon",
            valeurs: ["evolution"],
            serie: null,
            unites: { evolution: "%" },
          },
          mise_en_avant: "Gros électroménager",
          donnees: { categories: rayons, series: [{ nom: "Évolution", valeurs: evolutions }] },
        }),
      ],
    }),
    preuve("sections[1].diapositives[5]", {
      titre: "Le chiffre d'affaires mensuel reste stable dans les quatre grandes régions.",
      sous_titre: "Chiffre d'affaires par mois et par région, 2026",
      annexe: true,
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[1].diapositives[5].graphiques[0]", "ca-mois-region", {
          composition: "barres_groupees",
          encodage: { categorie: "mois", valeurs: ["ca"], serie: "region", unites: { ca: "€" } },
          donnees: { categories: mois, series: groupees },
        }),
      ],
    }),
    preuve("sections[1].diapositives[6]", {
      titre: "Les cinq canaux progressent ; mars 2026 marque l'ouverture de la livraison partout.",
      sous_titre: "Part de clients actifs par canal, 2026",
      commentaire:
        "Cinq séries, le plafond de la règle : la légende nomme les courbes, sans étiquette directe.",
      annexe: true,
      mesure: "Clients actifs",
      graphiques: [
        graphique("sections[1].diapositives[6].graphiques[0]", "clients-par-canal", {
          composition: "courbe",
          encodage: { categorie: "mois", valeurs: ["part"], serie: "canal", unites: { part: "%" } },
          mise_en_avant: "2026-03",
          donnees: { categories: mois, series: courbes },
        }),
      ],
    }),
    preuve("sections[1].diapositives[7]", {
      titre: "Le web pèse plus dans l'Ouest en 2026 qu'en 2025.",
      sous_titre: "Chiffre d'affaires par région et par canal, 2025 et 2026",
      commentaire:
        "Deux graphiques empilés côte à côte, légende de trois séries aux noms longs dans une demi-largeur.",
      annexe: true,
      mesure: "Chiffre d'affaires",
      graphiques: [2025, 2026].map((annee, k) =>
        graphique(`sections[1].diapositives[7].graphiques[${k}]`, `ca-region-canal-${annee}`, {
          composition: "barres_empilees",
          encodage: { categorie: "region", valeurs: ["ca"], serie: "canal", unites: { ca: "€" } },
          donnees: {
            categories: REGIONS,
            series: canaux.slice(0, 3).map((nom, c) => ({
              nom,
              valeurs: REGIONS.map((_, r) =>
                Math.round((5 - c * 1.4 + r * 0.3 + k * (c === 2 ? 0.6 : 0)) * 1_000_000),
              ),
            })),
          },
        }),
      ),
    }),
    preuve("sections[1].diapositives[8]", {
      titre: "Le panier moyen web reste masqué tant que la colonne est sensible.",
      sous_titre: "Indicateurs du site, troisième trimestre 2026",
      annexe: true,
      graphiques: [
        graphique("sections[1].diapositives[8].graphiques[0]", "kpi-web", {
          composition: "rangee_kpi",
          encodage: {
            categorie: null,
            valeurs: ["commandes", "panier_web", "taux_conversion"],
            serie: null,
            unites: { commandes: null, panier_web: "€", taux_conversion: "%" },
          },
          donnees: [
            { libelle: "Commandes en ligne", valeur: 61_240 },
            { libelle: "Panier moyen web", valeur: null },
            { libelle: "Taux de conversion", valeur: 2.84 },
          ],
        }),
      ],
    }),
    ...CAS_UNITE_LONGUE(mois),
    ...CAS_DENSES(rayons),
  ];
}

/** Unité longue (« EUR ») : axes, étiquettes de valeur, deux analyses côte à côte, colonne masquée. */
function CAS_UNITE_LONGUE(mois: string[]): Diapositive[] {
  const unite = { ca: "EUR" };
  const regions = ["Nord", "Ouest", "Sud-Est", "Île-de-France"];
  const barres = (chemin: string, analyse: string, nom: string, facteur: number) =>
    graphique(chemin, analyse, {
      composition: "barres",
      encodage: { categorie: "region", valeurs: ["ca"], serie: null, unites: unite },
      mise_en_avant: "Île-de-France",
      donnees: {
        categories: regions,
        series: [{ nom, valeurs: [128_400, 96_200, 171_300, 300_000].map((v) => v * facteur) }],
      },
    });
  return [
    preuve("sections[1].diapositives[9]", {
      titre: "Unité longue : l'axe des valeurs garde « 300 k » en entier.",
      annexe: true,
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[1].diapositives[9].graphiques[0]", "ca-mois-region-eur", {
          composition: "barres_groupees",
          encodage: { categorie: "mois", valeurs: ["ca"], serie: "region", unites: unite },
          donnees: {
            categories: mois.slice(0, 6),
            series: regions.slice(0, 3).map((nom, r) => ({
              nom,
              valeurs: mois.slice(0, 6).map((_, m) => 120_000 + r * 60_000 + m * 9_000),
            })),
          },
        }),
      ],
    }),
    preuve("sections[1].diapositives[10]", {
      titre: "Unité longue : courbe, graduations sans unité répétée.",
      annexe: true,
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[1].diapositives[10].graphiques[0]", "ca-courbe-eur", {
          composition: "courbe",
          encodage: { categorie: "mois", valeurs: ["ca"], serie: null, unites: unite },
          donnees: {
            categories: mois,
            series: [
              { nom: "Chiffre d'affaires", valeurs: mois.map((_, m) => 210_000 + m * 14_500) },
            ],
          },
        }),
      ],
    }),
    preuve("sections[1].diapositives[11]", {
      titre: "Deux analyses côte à côte : étiquettes entières et en-têtes distincts.",
      annexe: true,
      graphiques: [
        barres("sections[1].diapositives[11].graphiques[0]", "ca-par-region-2025", "CA", 1),
        barres("sections[1].diapositives[11].graphiques[1]", "ca-par-region-2026", "CA", 1.2),
      ],
    }),
    preuve("sections[1].diapositives[12]", {
      titre: "Unité longue : contributions signées.",
      annexe: true,
      mesure: "Contribution à l'écart de marge",
      graphiques: [
        graphique("sections[1].diapositives[12].graphiques[0]", "pourquoi-marge-eur", {
          composition: "contributions",
          candidates: ["contributions", "tableau"],
          encodage: {
            categorie: "rayon",
            valeurs: ["contribution"],
            serie: null,
            unites: { contribution: "EUR" },
          },
          donnees: {
            categories: ["Alimentaire", "Maison", "Textile"],
            series: [{ nom: "Contribution", valeurs: [171_300, 42_000, -128_400] }],
          },
        }),
      ],
    }),
    preuve("sections[1].diapositives[13]", {
      titre: "Colonne de texte masquée : alignée à gauche, comme les autres textes.",
      annexe: true,
      graphiques: [
        graphique("sections[1].diapositives[13].graphiques[0]", "tableau-masque", {
          composition: "tableau",
          candidates: ["tableau"],
          donnees: {
            colonnes: ["Magasin", "Responsable", "Chiffre d'affaires (EUR)"],
            lignes: [
              ["Lyon", "•••", "300 412"],
              ["Paris", "•••", "171 300"],
              ["Lille", "•••", "96 200"],
            ],
            restantes: 0,
          },
        }),
      ],
    }),
  ];
}

/**
 * Spec 57 aux plafonds : 20 lignes de réalisé (`MAX_CATEGORIES`) dans la largeur commentée, et
 * deux cascades de 12 étapes (`DECOMPOSITION_MODALITES`) à demi-largeur. Données de banc d'essai,
 * générées ici (le serveur les calculerait).
 */
function CAS_DENSES(rayons: string[]): Diapositive[] {
  const realise = rayons.map((_, i) => Math.round((980 - i * 37 + (i % 3) * 21) * 1000));
  const objectif = rayons.map((_, i) => Math.round((960 - i * 36) * 1000));
  const atteinte = realise.map((r, i) => Math.round((r / (objectif[i] ?? 1)) * 1000) / 10);
  const etapes = (signe: number) =>
    rayons.slice(0, 12).map((categorie, i) => ({
      categorie,
      valeur: Math.round((i % 4 === 3 ? -1 : 1) * signe * (420 - i * 29) * 1000),
    }));
  const cascade = (k: number, libelle: string, signe: number) => {
    const pas = etapes(signe);
    const depart = 18_400_000;
    return graphique(`sections[1].diapositives[15].graphiques[${k}]`, `pourquoi-dense-${k}`, {
      composition: "cascade",
      candidates: ["cascade", "contributions", "tableau"],
      libelle,
      encodage: encodageCascade("rayon"),
      donnees: {
        depart: { libelle: "Départ", valeur: depart },
        etapes: pas,
        arrivee: { libelle: "Arrivée", valeur: depart + pas.reduce((s, e) => s + e.valeur, 0) },
      },
    });
  };
  return [
    preuve("sections[1].diapositives[14]", {
      titre: "Vingt rayons face à leur objectif : le plafond de la règle.",
      commentaire:
        "Vingt lignes dans la largeur commentée : repères et taux restent sur leur ligne.",
      annexe: true,
      mesure: "Chiffre d'affaires",
      graphiques: [
        graphique("sections[1].diapositives[14].graphiques[0]", "objectif-par-rayon", {
          composition: "realise_objectif",
          candidates: ["realise_objectif", "barres_groupees", "tableau"],
          encodage: {
            categorie: "rayon",
            valeurs: ["ca", "objectif_ca"],
            serie: null,
            unites: { ca: "€", objectif_ca: "€" },
            objectif: "objectif_ca",
          },
          donnees: { categories: rayons, realise, objectif, atteinte_pct: atteinte },
        }),
      ],
    }),
    preuve("sections[1].diapositives[15]", {
      titre: "Douze étapes à demi-largeur : le plafond des modalités d'une décomposition.",
      commentaire:
        "Quatorze colonnes ne tiennent pas à demi-largeur : la cascade passe en lignes, de haut en bas.",
      annexe: true,
      mesure: "Marge brute",
      graphiques: [cascade(0, "Hausse", 1), cascade(1, "Baisse", -1)],
    }),
  ];
}

function mois12(): string[] {
  return Array.from({ length: 12 }, (_, i) => `2026-${String(i + 1).padStart(2, "0")}`);
}

export const SUPPORT_DEMO: Support = {
  format: 2,
  titre: "Ventes 2026 : Lyon porte la croissance du réseau",
  sous_titre: "Revue du troisième trimestre, magasins de France métropolitaine",
  marque: null,
  diapositives: DIAPOSITIVES,
};

/** Petit logo SVG (pastille et nom), en adresse `data:` comme celui que rend `lire_support`. */
function logoSvg(fond: string, texte: string, nom: string): string {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="168" height="48" viewBox="0 0 168 48"><rect width="48" height="48" rx="10" fill="${fond}"/><text x="24" y="32" font-family="Georgia, serif" font-size="22" font-weight="700" fill="${texte}" text-anchor="middle">${nom.charAt(0)}</text><text x="60" y="32" font-family="Georgia, serif" font-size="20" fill="${fond}">${nom}</text></svg>`;
  return `data:image/svg+xml;base64,${btoa(String.fromCharCode(...new TextEncoder().encode(svg)))}`;
}

export interface ThemeGalerie {
  id: string;
  libelle: string;
  marque: Marque | null;
  logo: string | null;
}

export const THEMES: ThemeGalerie[] = [
  { id: "clair", libelle: "Sans marque, clair", marque: null, logo: null },
  {
    id: "sombre",
    libelle: "Sans marque, sombre",
    marque: { nom: null, sombre: true, couleurs: {}, polices: {}, series: [], logo: null },
    logo: null,
  },
  {
    id: "entreprise",
    libelle: "Marque claire (Boréal)",
    marque: {
      nom: "Boréal Distribution",
      sombre: false,
      couleurs: { primary: "#0B3D91", text: "#16202E", background: "#FFFFFF", accent: "#C26A12" },
      polices: { heading: "Merriweather", body: "Inter" },
      series: ["#0B3D91", "#C26A12", "#3567B5", "#5E86C4", "#082A63"],
      logo: "logo.svg",
    },
    logo: logoSvg("#0B3D91", "#FFFFFF", "Boréal"),
  },
  {
    id: "nocturne",
    libelle: "Marque sombre (Nocturne)",
    marque: {
      nom: "Nocturne Analytics",
      sombre: true,
      couleurs: { primary: "#4FD1C5", text: "#E6EDF3", background: "#0F1720", accent: "#F6AD55" },
      polices: { heading: "Montserrat", body: "Montserrat" },
      series: ["#4FD1C5", "#F6AD55", "#2FA89D", "#7FE0D6", "#1F7A72"],
      logo: "logo.svg",
    },
    logo: logoSvg("#4FD1C5", "#0F1720", "Nocturne"),
  },
];

/** Le support de démonstration habillé d'un thème. */
export function supportAvecTheme(theme: ThemeGalerie): Support {
  return { ...SUPPORT_DEMO, marque: theme.marque };
}
