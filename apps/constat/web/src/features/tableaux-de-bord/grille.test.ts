import { describe, expect, it } from "vitest";
import { ECHELLE_AFFICHAGE } from "@/features/chat/affichages";
import type { Composition, Graphique } from "@/features/visionneuse/types";
import type { PlaceVignette, ProjetOuvert } from "@/lib/projets";
import { colonnesPour, dimensionner, disposer, variablesChiffre } from "./grille";
import { chiffre, vignette } from "./harnaisTableaux";
import { signatureDonnees } from "./useTableauDeBord";

// Spec 112 : la grille de l'agent et son repli, la taille d'un dessin dans sa vignette, ce qui fait
// relire un tableau.

const poser = (places: Record<string, [number, number, number, number]>) =>
  Object.entries(places).map(([titre, [colonne, ligne, largeur, hauteur]]) =>
    vignette(titre, { place: { colonne, ligne, largeur, hauteur } satisfies PlaceVignette }),
  );
// Une colonne de trois chiffres à côté d'un grand graphique, puis un tableau.
const COLONNE = poser({
  graphique: [4, 1, 9, 3],
  c1: [1, 1, 3, 1],
  c2: [1, 2, 3, 1],
  c3: [1, 3, 3, 1],
  detail: [1, 4, 12, 3],
});

describe("grille", () => {
  it("garde les places de l'agent sur un panneau large", () => {
    const placees = disposer(COLONNE, colonnesPour(1200));
    expect(placees.find((p) => p.vignette.titre === "graphique")).toMatchObject({
      gridColumn: "4 / span 9",
      gridRow: "1 / span 3",
    });
  });

  // Bugs attrapés : un trou à droite d'un chiffre seul ; le grand graphique lu au milieu de la colonne
  // de chiffres ; deux graphiques côte à côte dans 300 px.
  it("se replie en deux colonnes sans trou, les chiffres ensemble", () => {
    const placees = disposer(COLONNE, colonnesPour(688));
    expect(placees.map((p) => [p.vignette.titre, p.gridColumn])).toEqual([
      ["c1", "span 1"],
      ["c2", "span 1"],
      ["c3", "span 2"],
      ["graphique", "span 2"],
      ["detail", "span 2"],
    ]);
  });

  it("n'a qu'une colonne dans un panneau étroit", () => {
    const placees = disposer(COLONNE, colonnesPour(328));
    expect(new Set(placees.map((p) => p.gridColumn))).toEqual(new Set(["span 1"]));
  });
});

describe("dessin dans sa vignette", () => {
  const dessin = (composition: Composition, donnees: unknown) =>
    ({ ...chiffre(1), composition, donnees }) as unknown as Graphique;
  const barres = (nombre: number) =>
    dessin("barres", { categories: Array.from({ length: nombre }, (_, i) => `v${i}`), series: [] });

  it("prend toute la place à l'échelle habituelle", () => {
    const taille = dimensionner(barres(5), { largeur: 600, hauteur: 300 });
    expect(taille).toMatchObject({ echelle: ECHELLE_AFFICHAGE, tropLarge: false, tropHaut: false });
    expect(taille.largeur * taille.echelle).toBeCloseTo(600, -1);
  });

  // Bug attrapé (vu sur la galerie) : les pourcentages d'un anneau coupés à droite, sans rien qui le dise.
  it("réduit une forme trop large, puis la fait défiler plutôt que de la couper", () => {
    const anneau = dessin("anneau", { categories: ["a"], series: [], parts_pct: [100] });
    const reduit = dimensionner(anneau, { largeur: 340, hauteur: 300 });
    expect(reduit.echelle).toBeLessThan(ECHELLE_AFFICHAGE);
    expect(reduit.tropLarge).toBe(false);

    expect(dimensionner(anneau, { largeur: 250, hauteur: 300 }).tropLarge).toBe(true);
  });

  // Bug attrapé : quarante barres tassées dans la hauteur de la vignette, illisibles.
  it("ne tasse pas des barres nombreuses : elles défilent vers le bas", () => {
    expect(dimensionner(barres(40), { largeur: 600, hauteur: 300 }).tropHaut).toBe(true);
  });

  // Bug attrapé (premier échange réel) : deux canaux croisés avec cinq catégories, 80 px de cases en haut
  // d'une vignette de 700 px, et le reste vide.
  it("agrandit les cases d'une carte de chaleur pour remplir sa place, sans la dépasser", () => {
    const carte = (nombre: number) =>
      dessin("carte_chaleur", {
        lignes: Array.from({ length: nombre }, (_, i) => `l${i}`),
        colonnes: ["a", "b"],
        valeurs: [],
      });
    const place = { largeur: 900, hauteur: 700 };
    const occupee = (nombre: number) => {
      const { hauteur, echelle } = dimensionner(carte(nombre), place);
      return hauteur * echelle;
    };
    expect(occupee(2)).toBeGreaterThan(place.hauteur / 2);
    expect(occupee(6)).toBeLessThanOrEqual(place.hauteur);
  });

  // Bug attrapé : « 98 765 432 » coupé à « 98 765 » dans une vignette étroite, sans rien qui le dise.
  it("passe un nombre trop long à une taille plus petite, puis le réduit ou défile", () => {
    const long = chiffre(98_765_432);
    const taille = (largeur: number) => variablesChiffre(long, largeur)?.["--text-figure-xl"];
    expect(taille(600)).not.toBe(taille(180));

    // Dix caractères à 24 px : la place que le dessin garde, quelle que soit la vignette.
    expect(dimensionner(long, { largeur: 90, hauteur: 80 }).largeur).toBeGreaterThanOrEqual(144);
    expect(dimensionner(long, { largeur: 60, hauteur: 80 }).tropLarge).toBe(true);
  });
});

describe("ce qui fait relire un tableau", () => {
  const projet = (champs: object = {}) =>
    ({
      sources: [{ table: "ventes", depose_le: "2026-12-01", lignes: 10, colonnes: [] }],
      contrats: { ventes: { colonnes: [] } },
      metriques: [],
      supports: [],
      ...champs,
    }) as unknown as ProjetOuvert;
  const source = { table: "ventes", depose_le: "2026-12-01", lignes: 10, colonnes: [] };

  it.each([
    ["un dépôt", { sources: [{ ...source, depose_le: "2026-12-02" }] }],
    ["une source archivée", { sources: [{ ...source, archive: true }] }],
    ["un contrat", { contrats: { ventes: { colonnes: [{ nom: "ville", sensible: true }] } } }],
    ["une métrique", { metriques: [{ id: "ca" }] }],
    ["un contrôle de qualité", { qualite: { ventes: { bloquant: true } } }],
  ])("%s", (_cas, champs) => {
    expect(signatureDonnees(projet(champs))).not.toBe(signatureDonnees(projet()));
  });

  // Bug attrapé : chaque relecture du projet (un support composé, une ligne épinglée) recalcule tout.
  it("ni un support, ni une source épinglée", () => {
    const range = projet({
      supports: [{ support: "bilan" }],
      sources: [{ ...source, epingle: true }],
    });
    expect(signatureDonnees(range)).toBe(signatureDonnees(projet()));
  });
});
