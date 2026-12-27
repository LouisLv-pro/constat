// Un petit catalogue à la forme de `lire_trames`, pour la galerie de développement et les tests. Le vrai
// (36 trames, 16 grilles) vient de l'agent.

import type { CatalogueTableaux, GrilleTableau, RoleVignette, Trame } from "@/lib/projets";

type Place = [role: RoleVignette, colonne: number, ligne: number, largeur: number, hauteur: number];

const grille = (id: string, nom: string, places: Place[]): GrilleTableau => ({
  id,
  nom,
  places: places.map(([role, colonne, ligne, largeur, hauteur]) => ({
    role,
    colonne,
    ligne,
    largeur,
    hauteur,
  })),
});

const GRILLES = [
  grille("equilibree", "Équilibrée", [
    ["chiffre", 1, 1, 3, 1],
    ["chiffre", 4, 1, 3, 1],
    ["chiffre", 7, 1, 3, 1],
    ["chiffre", 10, 1, 3, 1],
    ["evolution", 1, 2, 6, 3],
    ["comparaison", 7, 2, 6, 3],
    ["comparaison", 1, 5, 6, 3],
    ["detail", 7, 5, 6, 3],
  ]),
  grille("deux_colonnes", "Deux colonnes", [
    ["evolution", 1, 1, 6, 3],
    ["evolution", 7, 1, 6, 3],
    ["comparaison", 1, 4, 6, 3],
    ["comparaison", 7, 4, 6, 3],
  ]),
  grille("chiffres_seuls", "Chiffres seuls", [
    ["chiffre", 1, 1, 6, 1],
    ["chiffre", 7, 1, 6, 1],
  ]),
];

function trame(
  nom: string,
  famille: string,
  pour: string,
  onglets: [titre: string, grille: string][],
  raison: string | null = null,
): Trame {
  return {
    id: nom.toLowerCase().replaceAll(/\W+/g, "_"),
    nom,
    famille,
    pour,
    possible: raison === null,
    raison,
    onglets: onglets.map(([titre, idGrille]) => ({
      titre,
      grille: idGrille,
      vignettes: (GRILLES.find((g) => g.id === idGrille)?.places ?? []).map(({ role }) => ({
        role,
        montre: "la mesure",
      })),
    })),
    filtres: ["Période"],
  };
}

export const CATALOGUE_DEMO: CatalogueTableaux = {
  familles: [
    { id: "suivi", nom: "Suivi" },
    { id: "metiers", nom: "Métiers" },
  ],
  grilles: GRILLES,
  trames: [
    trame(
      "Cumul de l'année",
      "suivi",
      "Savoir où en est l'année à ce jour.",
      [["Cumul", "equilibree"]],
      "demande une date",
    ),
    trame("Suivi mensuel", "suivi", "Faire le point chaque mois.", [
      ["Le mois", "equilibree"],
      ["Par segment", "deux_colonnes"],
    ]),
    trame("Clients", "metiers", "Suivre la clientèle : nouveaux, perdus.", [
      ["La clientèle", "equilibree"],
      ["Fidélité", "deux_colonnes"],
      ["En bref", "chiffres_seuls"],
    ]),
    trame("Stocks", "metiers", "Éviter les ruptures et le trop-plein.", [
      ["Niveaux", "equilibree"],
    ]),
  ],
};
