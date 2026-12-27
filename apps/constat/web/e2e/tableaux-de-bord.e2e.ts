// Tableaux de bord (spec 112) : demander, filtrer, mettre à jour les données, modifier, ranger.
import { readdir } from "node:fs/promises";
import path from "node:path";
import type { Page } from "@playwright/test";
import type {
  CatalogueTableaux,
  ChoixFiltre,
  FicheTableau,
  TableauLu,
  VignetteLue,
} from "../src/lib/projets.ts";
import type { ClientBac } from "./bac/client.ts";
import type { AppelOutil, Scenario } from "./bac/fauxModele.ts";
import type { Bac } from "./bac/pile.ts";
import { envoyer, expect, messages, ouvrirProjet, saisie, test } from "./essai.ts";

// --- Ce que le faux modèle compose ------------------------------------------------------------------

const TITRE = "Suivi des ventes";
const DEMANDE = "Fais un tableau de bord des ventes";
const PRET = "Le tableau de bord est prêt.";
const FILTRES = [
  { libelle: "Ville", colonnes: ["ventes.ville"] },
  { libelle: "Période", colonnes: ["ventes.date"] },
];

const interroger = (id: string, sql: string, description: string): AppelOutil => ({
  nom: "interroger",
  args: { id, sql, description },
});
const composer = (args: { onglets: object[]; tableau?: string }): AppelOutil => ({
  nom: "composer_tableau_de_bord",
  args: { titre: TITRE, filtres: FILTRES, ...args },
});

const ANALYSES = [
  interroger("ca", "SELECT sum(ca) AS ca FROM ventes", "CA en euros"),
  interroger("lignes", "SELECT count(*) AS lignes FROM ventes", "Lignes de la source"),
  interroger(
    "ca-ville",
    "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ville",
    "CA par ville en euros",
  ),
  interroger(
    "moyenne-ville",
    "SELECT ville, avg(ca) AS ca_moyen FROM ventes GROUP BY ville ORDER BY ville",
    "CA moyen d'une ligne, par ville",
  ),
  interroger(
    "ca-mois",
    "SELECT date, sum(ca) AS ca FROM ventes GROUP BY date ORDER BY date",
    "CA par mois en euros",
  ),
  interroger(
    "ca-canal",
    "SELECT canal, sum(ca) AS ca FROM ventes GROUP BY canal ORDER BY canal",
    "CA par canal en euros",
  ),
  interroger(
    "marge-canal",
    "SELECT canal, sum(marge) AS marge FROM ventes GROUP BY canal ORDER BY canal",
    "Marge par canal en euros",
  ),
];
const VUE = {
  titre: "Vue d'ensemble",
  vignettes: [
    { analyse: "ca", titre: "CA total" },
    { analyse: "lignes", titre: "Lignes vendues" },
    { analyse: "ca-ville", titre: "CA par ville", forme: "tableau" },
    { analyse: "moyenne-ville", titre: "CA moyen par ville", forme: "tableau" },
    { analyse: "ca-mois", titre: "CA par mois" },
  ],
};
const CANAUX = {
  titre: "Canaux",
  vignettes: [
    { analyse: "ca-canal", titre: "CA par canal", forme: "tableau" },
    { analyse: "marge-canal", titre: "Marge par canal", forme: "tableau" },
  ],
};
const COMPOSITION: Scenario = {
  quand: DEMANDE,
  etapes: [
    { outils: ANALYSES },
    { outils: [composer({ onglets: [VUE, CANAUX] })] },
    { texte: PRET },
  ],
};
/** Le modèle ne répond qu'au bout de six secondes : la file de l'agent est prise. */
const TOUR_LENT: Scenario = {
  quand: "tour qui dure",
  etapes: [{ attente: 6_000, texte: "Fin du tour lent." }],
};

// --- L'agent, sans l'interface ----------------------------------------------------------------------

const fiches = async (client: ClientBac, projet: string) =>
  (await client.lire<{ tableaux_de_bord: FicheTableau[] }>("ouvrir", { projet })).tableaux_de_bord;

const lire = async (
  client: ClientBac,
  projet: string,
  tableau: string,
  choix: { onglet?: string; filtres?: Record<string, ChoixFiltre> } = {},
) =>
  (
    await client.lire<{ tableau_de_bord: TableauLu }>("lire_tableau_de_bord", {
      projet,
      tableau,
      ...choix,
    })
  ).tableau_de_bord;

const vignetteLue = (lu: TableauLu, titre: string) => lu.vignettes.find((v) => v.titre === titre)!;

/** Les cellules d'une vignette « tableau », telles que l'agent les donne à dessiner. */
function cellulesLues({ graphique }: VignetteLue): string[] {
  if (graphique?.composition !== "tableau") throw new Error("La vignette n'est pas un tableau.");
  return graphique.donnees.lignes.flat();
}

/** Un projet d'exemple avec le tableau « Suivi des ventes », composé dans une autre conversation. */
async function preparer(bac: Bac, client: ClientBac, nom: string, scenario = COMPOSITION) {
  bac.modele.ajouter([scenario]);
  const projet = await client.exemple(nom);
  await client.demander(projet, DEMANDE);
  const [fiche] = await fiches(client, projet);
  return { projet, tableau: fiche!.tableau };
}

// --- Repères et gestes ------------------------------------------------------------------------------

const barre = (page: Page) => page.getByRole("complementary", { name: "Projet" });
const panneau = (page: Page) => page.getByRole("complementary", { name: "Tableau de bord" });
const arreter = (page: Page) => page.getByRole("button", { name: "Arrêter" });
const vignette = (page: Page, titre: string) =>
  panneau(page).getByRole("figure", { name: titre, exact: true });
const cellules = (page: Page, titre: string) => vignette(page, titre).getByRole("cell");
const onglet = (page: Page, nom: string) => panneau(page).getByRole("tab", { name: nom });
const filtreVille = (page: Page) =>
  panneau(page)
    .getByRole("group", { name: "Filtres" })
    .getByRole("button", { name: /^Ville/ });
const versions = (page: Page, affichee: number) =>
  panneau(page).getByRole("button", {
    name: `Versions du tableau de bord, version ${affichee} affichée`,
  });
const ligne = (page: Page, titre: string) =>
  barre(page)
    .getByRole("list", { name: "Tableaux de bord" })
    .getByRole("button", { name: new RegExp(`^${titre}`) });

async function deplierTableaux(page: Page) {
  const groupe = barre(page).getByRole("button", { name: /^Tableaux de bord \d/ });
  await expect(groupe).toBeVisible();
  if ((await groupe.getAttribute("aria-expanded")) !== "true") await groupe.click();
}

/** Ouvre le tableau par la barre du projet, dans une nouvelle conversation. */
async function ouvrirTableau(page: Page, projet: string, titre = TITRE) {
  await ouvrirProjet(page, projet);
  await deplierTableaux(page);
  await ligne(page, titre).click();
  await expect(panneau(page).getByRole("heading", { level: 2, name: titre })).toBeVisible();
}

async function choisirVille(page: Page, ville: string) {
  await filtreVille(page).click();
  await page
    .getByRole("dialog", { name: "Filtre Ville" })
    .getByRole("option", { name: new RegExp(`^${ville}`) })
    .click();
  await page.keyboard.press("Escape");
  await expect(filtreVille(page)).toHaveText(`Ville : ${ville}`);
}

async function actionDeLigne(page: Page, titre: string, action: string) {
  await barre(page)
    .getByRole("button", { name: `Actions pour le tableau de bord « ${titre} »` })
    .click();
  await page.getByRole("menuitem", { name: new RegExp(`^${action}`) }).click();
  // Tant que le menu se ferme, le reste de la page est caché aux rôles : « absent » serait vrai à tort.
  await expect(page.getByRole("menu")).toHaveCount(0);
}

async function choisirMiseEnPage(page: Page, nomOnglet: string, grille: string) {
  await panneau(page)
    .getByRole("button", { name: `Mise en page de l'onglet « ${nomOnglet} »` })
    .click();
  await page.getByRole("menuitemradio", { name: grille, exact: true }).click();
}

// --- La source ----------------------------------------------------------------------------------------

type LigneVente = { date: string; ville: string; canal: string; ca: number; marge: number };

/** `ventes.csv` du projet, avec 100 € de chiffre d'affaires en plus à chaque ligne. */
async function ventesRelevees(client: ClientBac, projet: string): Promise<LigneVente[]> {
  const [, ...lignes] = (await client.fichier(projet, "sources", "ventes.csv")).trim().split("\n");
  return lignes.map((texte) => {
    const [date, ville, canal, ca, marge] = texte.split(",");
    return {
      date: date!,
      ville: ville!,
      canal: canal!,
      ca: Number(ca) + 100,
      marge: Number(marge),
    };
  });
}

const enCsv = (lignes: LigneVente[], colonnes: (keyof LigneVente)[]) =>
  [colonnes.join(","), ...lignes.map((l) => colonnes.map((c) => l[c]).join(","))].join("\n");

/** Le total attendu, compté ici et pas par l'agent, écrit comme à l'écran. */
const caDe = (lignes: LigneVente[], garder: Partial<LigneVente>) =>
  lignes
    .filter((l) => Object.entries(garder).every(([c, v]) => l[c as keyof LigneVente] === v))
    .reduce((somme, l) => somme + l.ca, 0)
    .toLocaleString("fr-FR");

/** Dépose de nouveau `ventes.csv` par la barre : l'app relit le projet, comme chez l'utilisateur. */
async function redeposer(page: Page, contenu: string) {
  await barre(page)
    .getByLabel("Choisir des fichiers à ajouter comme sources")
    .setInputFiles([{ name: "ventes.csv", mimeType: "text/csv", buffer: Buffer.from(contenu) }]);
  await expect(barre(page).getByRole("list", { name: "Compte rendu du dépôt" })).toContainText(
    "ventes.csv : ajouté",
  );
}

// --- Demander, filtrer, mettre à jour -----------------------------------------------------------------

test("demandé dans la conversation, il s'ouvre, se filtre, et suit un nouveau dépôt sans perdre l'onglet ni le filtre", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([COMPOSITION]);
  const projet = await client.exemple("Tableau demandé");
  await ouvrirProjet(page, projet);
  await envoyer(page, DEMANDE, PRET);
  await expect(panneau(page).getByRole("heading", { level: 2, name: TITRE })).toBeVisible();
  await expect(cellules(page, "CA par ville")).toHaveText(["Lyon", "362 730", "Nantes", "246 150"]);
  await expect(vignette(page, "CA total")).toContainText("608,9 k");

  await choisirVille(page, "Lyon");
  await expect(cellules(page, "CA par ville")).toHaveText(["Lyon", "362 730"]);
  await expect(vignette(page, "CA total")).toContainText("362,7 k");

  await onglet(page, "Canaux").click();
  const { tableau } = (await fiches(client, projet))[0]!;
  const lyonParCanal = async () => {
    const choix = { onglet: "o2", filtres: { f1: { valeurs: ["Lyon"] } } };
    return cellulesLues(vignetteLue(await lire(client, projet, tableau, choix), "CA par canal"));
  };
  const avant = await lyonParCanal();
  await expect(cellules(page, "CA par canal")).toHaveText(avant);

  const recues = bac.modele.requetes().length;
  const ventes = await ventesRelevees(client, projet);
  await redeposer(page, enCsv(ventes, ["date", "ville", "canal", "ca", "marge"]));
  await expect(cellules(page, "CA par canal")).toHaveText([
    "magasin",
    caDe(ventes, { ville: "Lyon", canal: "magasin" }),
    "web",
    caDe(ventes, { ville: "Lyon", canal: "web" }),
  ]);
  expect(await lyonParCanal()).not.toEqual(avant);
  await expect(cellules(page, "CA par canal")).toHaveText(await lyonParCanal());
  await expect(onglet(page, "Canaux")).toHaveAttribute("aria-selected", "true");
  await expect(filtreVille(page)).toHaveText("Ville : Lyon");
  await onglet(page, "Vue d'ensemble").click();
  await expect(cellules(page, "CA par ville")).toHaveText([
    "Lyon",
    caDe(ventes, { ville: "Lyon" }),
  ]);
  expect(bac.modele.requetes()).toHaveLength(recues);

  // Un rechargement revient aux filtres de départ, sur les données du jour.
  await page.reload();
  const toutes = [
    "Lyon",
    caDe(ventes, { ville: "Lyon" }),
    "Nantes",
    caDe(ventes, { ville: "Nantes" }),
  ];
  await expect(cellules(page, "CA par ville")).toHaveText(toutes);
  await panneau(page).getByRole("button", { name: "Fermer le tableau de bord" }).click();
  await expect(panneau(page)).toHaveCount(0);
  await messages(page)
    .getByRole("button", { name: /1 tableau de bord$/ })
    .click();
  await messages(page).getByRole("button", { name: "Ouvrir", exact: true }).click();
  await expect(cellules(page, "CA par ville")).toHaveText(toutes);
});

test("sans une colonne, sa vignette le dit, l'autre suit, et la correction se prépare sans partir", async ({
  page,
  client,
  bac,
}) => {
  const { projet, tableau } = await preparer(bac, client, "Colonne retirée");
  await ouvrirTableau(page, projet);
  await onglet(page, "Canaux").click();
  await expect(cellules(page, "Marge par canal")).toHaveCount(4);

  const ventes = await ventesRelevees(client, projet);
  await redeposer(page, enCsv(ventes, ["date", "ville", "canal", "ca"]));
  await expect(vignette(page, "Marge par canal")).toContainText("ventes.marge a disparu");
  await expect(cellules(page, "Marge par canal")).toHaveCount(0);
  await expect(cellules(page, "CA par canal")).toHaveText([
    "magasin",
    caDe(ventes, { canal: "magasin" }),
    "web",
    caDe(ventes, { canal: "web" }),
  ]);

  const { erreur } = vignetteLue(
    await lire(client, projet, tableau, { onglet: "o2" }),
    "Marge par canal",
  );
  const recues = bac.modele.requetes().length;
  await vignette(page, "Marge par canal")
    .getByRole("button", { name: "Demander la correction : Marge par canal" })
    .click();
  await expect(saisie(page)).toHaveValue(erreur!.demande!);
  await expect(saisie(page)).toHaveValue(/« Marge par canal ».*ventes\.marge/);
  await expect(messages(page).getByText("Corrige la vignette")).toHaveCount(0);
  expect(bac.modele.requetes()).toHaveLength(recues);
});

// --- Pendant un tour ------------------------------------------------------------------------------------

test.describe("pendant un tour de l'agent", () => {
  /** Envoie le tour lent et attend que le modèle l'ait reçu. */
  async function occuperAgent(page: Page, bac: Bac) {
    const avant = bac.modele.requetes().length;
    await saisie(page).fill("Un tour qui dure");
    await saisie(page).press("Enter");
    await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
  }
  const fin = (page: Page) => messages(page).getByText("Fin du tour lent.");

  test("un filtre et un onglet répondent avant la fin du tour", async ({ page, client, bac }) => {
    const { projet } = await preparer(bac, client, "Filtre pendant un tour");
    bac.modele.ajouter([TOUR_LENT]);
    await ouvrirTableau(page, projet);
    await expect(cellules(page, "CA par ville")).toHaveCount(4);
    await occuperAgent(page, bac);

    await choisirVille(page, "Nantes");
    await expect(cellules(page, "CA par ville")).toHaveText(["Nantes", "246 150"]);
    await onglet(page, "Canaux").click();
    await expect(cellules(page, "CA par canal")).toHaveCount(4);
    await expect(arreter(page)).toBeVisible();
    await expect(fin(page)).toHaveCount(0);
    await expect(fin(page)).toBeVisible();
  });

  test("une mise en page qui attend la fin du tour ne retient pas les filtres", async ({
    page,
    client,
    bac,
  }) => {
    const { projet, tableau } = await preparer(bac, client, "Mise en page en attente");
    bac.modele.ajouter([TOUR_LENT]);
    await ouvrirTableau(page, projet);
    await expect(cellules(page, "CA par ville")).toHaveCount(4);
    await occuperAgent(page, bac);
    await choisirMiseEnPage(page, "Vue d'ensemble", "Deux colonnes");

    await choisirVille(page, "Nantes");
    await expect(cellules(page, "CA par ville")).toHaveText(["Nantes", "246 150"]);
    await expect(fin(page)).toHaveCount(0);
    expect((await fiches(client, projet))[0]!.version).toBe(1);

    await expect(fin(page)).toBeVisible();
    await expect(versions(page, 2)).toBeVisible();
    expect((await lire(client, projet, tableau)).onglets[0]!.grille).toBe("deux_colonnes");
    await expect(cellules(page, "CA par ville")).toHaveText(["Nantes", "246 150"]);
  });
});

// --- Mise en page ---------------------------------------------------------------------------------------

type Places = Record<string, { rangee: number; colonne: number; largeur: number }>;

/** Rangée, colonne et largeur (en douzièmes) de chaque vignette, mesurées à l'écran. */
const placesDessinees = (page: Page): Promise<Places> =>
  panneau(page)
    .getByRole("figure")
    .evaluateAll((figures) => {
      const cadre = figures[0]?.parentElement;
      if (!cadre) return {};
      const ecart = parseFloat(getComputedStyle(cadre).columnGap);
      const { left: gauche, width: total } = cadre.getBoundingClientRect();
      const douzieme = (total + ecart) / 12;
      const boites = figures.map((f) => f.getBoundingClientRect());
      const hauts = [...new Set(boites.map((b) => Math.round(b.top)))].sort((a, b) => a - b);
      return Object.fromEntries(
        figures.map((figure, i) => {
          const { left, top, width } = boites[i]!;
          return [
            figure.querySelector("h3")!.textContent,
            {
              rangee: hauts.indexOf(Math.round(top)),
              colonne: 1 + Math.round((left - gauche) / douzieme),
              largeur: Math.round((width + ecart) / douzieme),
            },
          ];
        }),
      );
    });

/** Les mêmes, telles que l'agent les donne. */
function placesLues({ vignettes }: TableauLu): Places {
  const lignes = [...new Set(vignettes.map((v) => v.place.ligne))].sort((a, b) => a - b);
  return Object.fromEntries(
    vignettes.map(({ titre, place: { ligne: rang, colonne, largeur } }) => [
      titre,
      { rangee: lignes.indexOf(rang), colonne, largeur },
    ]),
  );
}

test("une autre mise en page se dessine, se garde après un rechargement, sans perdre de vignette", async ({
  page,
  client,
  bac,
}) => {
  const { projet, tableau } = await preparer(bac, client, "Mise en page gardée");
  await ouvrirTableau(page, projet);
  await panneau(page).getByRole("button", { name: "Agrandir" }).click();
  const avant = placesLues(await lire(client, projet, tableau));
  await expect.poll(() => placesDessinees(page)).toEqual(avant);

  // Quatre places pour cinq vignettes : la cinquième passe à la suite.
  await choisirMiseEnPage(page, "Vue d'ensemble", "Deux colonnes");
  await expect(versions(page, 2)).toBeVisible();
  const lu = await lire(client, projet, tableau);
  const apres = placesLues(lu);
  expect(lu.onglets.map((o) => o.grille)[0]).toBe("deux_colonnes");
  expect(apres).not.toEqual(avant);
  expect(Object.keys(apres).sort()).toEqual(VUE.vignettes.map((v) => v.titre).sort());
  await expect.poll(() => placesDessinees(page)).toEqual(apres);

  await page.reload();
  await deplierTableaux(page);
  await ligne(page, TITRE).click();
  await panneau(page).getByRole("button", { name: "Agrandir" }).click();
  await expect.poll(() => placesDessinees(page)).toEqual(apres);
  await panneau(page)
    .getByRole("button", { name: "Mise en page de l'onglet « Vue d'ensemble »" })
    .click();
  await expect(page.getByRole("menuitemradio", { name: "Deux colonnes" })).toBeChecked();
});

// --- Catalogue ------------------------------------------------------------------------------------------

test("une trame choisie prépare le message, et le modèle la reçoit en entier à l'envoi", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([
    { quand: "la trame suivi mensuel", etapes: [{ texte: "Je remplis la trame." }] },
  ]);
  const projet = await client.exemple("Trame choisie");
  const { trames } = await client.lire<CatalogueTableaux>("lire_trames", { projet });
  const trame = trames.find((t) => t.nom === "Suivi mensuel")!;
  await ouvrirProjet(page, projet);
  const recues = bac.modele.requetes().length;

  await barre(page).getByRole("button", { name: "Nouveau tableau de bord" }).click();
  const catalogue = page.getByRole("dialog", { name: "Nouveau tableau de bord" });
  await catalogue.getByRole("searchbox", { name: "Rechercher une trame" }).fill("mensuel");
  await catalogue.getByRole("button", { name: trame.nom, exact: true }).click();
  await expect(catalogue).toHaveCount(0);
  await expect(saisie(page)).toHaveValue("Crée un tableau de bord avec la trame Suivi mensuel.");
  await expect(saisie(page)).toBeFocused();
  await expect(messages(page).getByText("Suivi mensuel")).toHaveCount(0);
  expect(bac.modele.requetes()).toHaveLength(recues);

  // Le message se complète avant de partir.
  await page.keyboard.press("End");
  await page.keyboard.type(" À filtrer par ville.");
  await page.keyboard.press("Enter");
  await expect(messages(page).getByText("Je remplis la trame.")).toBeVisible();
  const envoi = bac.modele.requetes()[recues]!.messages.map((m) => m.texte);
  expect(envoi).toContain(
    "Crée un tableau de bord avec la trame Suivi mensuel. À filtrer par ville.",
  );
  const contexte = envoi.filter((texte) => texte.startsWith("<contexte_tour>")).at(-1)!;
  const contenu = trame.onglets.flatMap((o) => [
    o.titre,
    o.grille,
    ...o.vignettes.map((v) => v.montre),
  ]);
  expect(contenu.length).toBeGreaterThan(10);
  expect(contenu.filter((texte) => !contexte.includes(texte))).toEqual([]);
  // Elle remplace la liste des autres trames.
  expect(contexte).not.toContain(trames.find((t) => t.nom === "Palmarès")!.pour);
});

// --- Modifier et rétablir -------------------------------------------------------------------------------

test("modifié depuis une autre conversation, il garde onglet et filtre, et l'ancienne version se rétablit", async ({
  page,
  client,
  bac,
}) => {
  const { projet, tableau } = await preparer(bac, client, "Tableau modifié");
  bac.modele.ajouter([
    {
      quand: "en barres",
      etapes: [
        {
          outils: [
            composer({
              tableau,
              onglets: [
                { titre: VUE.titre, vignettes: ["v1", "v2", "v3", "v4", "v5"].map(gardee) },
                {
                  titre: CANAUX.titre,
                  vignettes: [{ vignette: "v6", forme: "barres" }, gardee("v7")],
                },
              ],
            }),
          ],
        },
        { texte: "Le CA par canal est en barres." },
      ],
    },
  ]);
  const barres = vignette(page, "CA par canal").locator(".recharts-bar-rectangle");
  /** L'onglet, le filtre et les chiffres de la vignette que personne n'a touchée. */
  const rienDAutreNeChange = async () => {
    await expect(onglet(page, "Canaux")).toHaveAttribute("aria-selected", "true");
    await expect(filtreVille(page)).toHaveText("Ville : Lyon");
    await expect(cellules(page, "Marge par canal")).toHaveText(marges);
  };
  await ouvrirTableau(page, projet);
  await choisirVille(page, "Lyon");
  await onglet(page, "Canaux").click();
  const lu = await lire(client, projet, tableau, {
    onglet: "o2",
    filtres: { f1: { valeurs: ["Lyon"] } },
  });
  const [ca, marges] = ["CA par canal", "Marge par canal"].map((t) =>
    cellulesLues(vignetteLue(lu, t)),
  ) as [string[], string[]];
  await expect(cellules(page, "CA par canal")).toHaveText(ca);

  const recues = bac.modele.requetes().length;
  await envoyer(page, "Mets le CA par canal en barres", "Le CA par canal est en barres.");
  await expect(versions(page, 2)).toBeVisible();
  await expect(barres).toHaveCount(2);
  await expect(cellules(page, "CA par canal")).toHaveCount(0);
  await rienDAutreNeChange();
  // Le tableau ouvert part avec le message : sans ses ids, le modèle ne pourrait pas le modifier.
  const envoi = bac.modele
    .requetes()
    [recues]!.messages.map((m) => m.texte)
    .join("\n");
  expect(envoi).toContain(tableau);
  expect(envoi).toMatch(/v6 « CA par canal »/);

  await versions(page, 2).click();
  await page.getByRole("menuitemradio", { name: /^Version 1 / }).click();
  await expect(cellules(page, "CA par canal")).toHaveText(ca);
  await panneau(page).getByRole("button", { name: "Rétablir cette version" }).click();
  await expect(versions(page, 3)).toBeVisible();
  await expect(cellules(page, "CA par canal")).toHaveText(ca);
  await rienDAutreNeChange();

  await ouvrirTableau(page, projet);
  await onglet(page, "Canaux").click();
  await expect(versions(page, 3)).toBeVisible();
  await expect(cellules(page, "CA par canal")).toHaveCount(4);
  // La version remplacée reste sur le disque.
  expect(await client.fichier(projet, "tableaux-de-bord", tableau, "v2.json")).toContain("barres");
});

function gardee(id: string) {
  return { vignette: id };
}

// --- Ranger ---------------------------------------------------------------------------------------------

test("renommé dans la barre, il change de titre dans son panneau, et le garde", async ({
  page,
  client,
  bac,
}) => {
  const { projet } = await preparer(bac, client, "Tableau renommé");
  await ouvrirTableau(page, projet);
  await actionDeLigne(page, TITRE, "Renommer");
  const champ = barre(page).getByRole("textbox", { name: "Nouveau titre du tableau de bord" });
  await champ.fill("Point du lundi");
  await champ.press("Enter");
  await expect(panneau(page).getByRole("heading", { level: 2 })).toHaveText("Point du lundi");
  await expect(ligne(page, TITRE)).toHaveCount(0);
  expect((await fiches(client, projet)).map((f) => f.titre)).toEqual(["Point du lundi"]);

  await ouvrirTableau(page, projet, "Point du lundi");
  await expect(cellules(page, "CA par ville")).toHaveCount(4);
});

test("archivé il se retrouve, supprimé il part dans la corbeille avec ses versions", async ({
  page,
  client,
  bac,
}) => {
  const { projet, tableau } = await preparer(bac, client, "Tableau rangé");
  await ouvrirTableau(page, projet);
  await choisirMiseEnPage(page, "Vue d'ensemble", "Mosaïque");
  await expect(versions(page, 2)).toBeVisible();

  await actionDeLigne(page, TITRE, "Archiver");
  await expect(panneau(page)).toHaveCount(0);
  await expect(ligne(page, TITRE)).toHaveCount(0);
  await page.reload();
  await deplierTableaux(page);
  expect((await fiches(client, projet))[0]).toMatchObject({ tableau, archive: true });
  await barre(page).getByRole("button", { name: "1 archivé", exact: true }).click();
  await actionDeLigne(page, TITRE, "Désarchiver");
  await ligne(page, TITRE).click();
  await expect(cellules(page, "CA par ville")).toHaveCount(4);

  await actionDeLigne(page, TITRE, "Supprimer");
  const confirmation = page.getByRole("alertdialog");
  await confirmation.getByRole("button", { name: "Supprimer" }).click();
  await expect(confirmation).toHaveCount(0);
  await expect(panneau(page)).toHaveCount(0);
  await expect(ligne(page, TITRE)).toHaveCount(0);
  expect(await fiches(client, projet)).toEqual([]);
  await expect(client.fichier(projet, "tableaux-de-bord", tableau, "v1.json")).rejects.toThrow(
    "ENOENT",
  );
  const corbeille = await readdir(path.join(bac.dossier, "donnees", "corbeille"), {
    recursive: true,
  });
  const gardes = corbeille.filter((nom) => nom.includes(tableau)).map((nom) => path.basename(nom));
  expect(gardes).toEqual(expect.arrayContaining(["v1.json", "v2.json"]));
});

// --- Colonne sensible -----------------------------------------------------------------------------------

test("une colonne marquée sensible sort de la vignette, du filtre et du calcul, sans rouvrir le tableau", async ({
  page,
  client,
  bac,
}) => {
  // Une vignette cite une ville dans son titre, sa description et sa requête.
  const lyon = interroger(
    "ca-lyon",
    "SELECT sum(ca) AS ca FROM ventes WHERE ville = 'Lyon'",
    "CA de Lyon en euros",
  );
  const { projet, tableau } = await preparer(bac, client, "Ville devenue sensible", {
    quand: DEMANDE,
    etapes: [
      { outils: [...ANALYSES, lyon] },
      {
        outils: [
          composer({
            onglets: [
              {
                ...VUE,
                vignettes: [{ analyse: "ca-lyon", titre: "CA de Lyon" }, ...VUE.vignettes],
              },
              CANAUX,
            ],
          }),
        ],
      },
      { texte: PRET },
    ],
  });
  const calcul = page.getByRole("dialog");
  const voirLeCalcul = async (titre: string) => {
    await vignette(page, titre)
      .getByRole("button", { name: `Actions : ${titre}` })
      .click();
    await page.getByRole("menuitem", { name: "Voir le calcul" }).click();
    await expect(calcul.getByRole("heading", { name: titre })).toBeVisible();
  };
  await ouvrirTableau(page, projet);
  await choisirVille(page, "Lyon");
  await expect(cellules(page, "CA par ville")).toHaveText(["Lyon", "362 730"]);
  await voirLeCalcul("CA de Lyon");
  await expect(calcul).toContainText("'Lyon'");
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Paramètres" }).click();
  const parametres = page.getByRole("dialog", { name: "Paramètres", exact: true });
  await parametres
    .getByRole("navigation", { name: "Rubriques des paramètres" })
    .getByRole("button", { name: "Données" })
    .click();
  await parametres.getByRole("button", { name: /^ville texte/ }).click();
  await parametres.getByLabel("ville est sensible").check();
  await parametres.getByRole("button", { name: "Enregistrer", exact: true }).click();
  await expect(parametres.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(parametres).toHaveCount(0);

  await expect(cellules(page, "CA par ville")).toHaveCount(4);
  await expect(panneau(page)).not.toContainText(/Lyon|Nantes/);
  await expect(filtreVille(page)).toBeDisabled();
  await expect(panneau(page)).toContainText("Filtre Ville désactivé.");
  const lu = await lire(client, projet, tableau, { filtres: { f1: { valeurs: ["Lyon"] } } });
  expect(JSON.stringify(lu)).not.toMatch(/Lyon|Nantes/);
  expect(lu.filtres.find((f) => f.id === "f1")).toMatchObject({ actif: false, options: [] });
  await expect(cellules(page, "CA par ville")).toHaveText(
    cellulesLues(vignetteLue(lu, "CA par ville")),
  );
  await voirLeCalcul(lu.vignettes.find((v) => v.id === "v1")!.titre);
  await expect(calcul).not.toContainText("Lyon");
});
