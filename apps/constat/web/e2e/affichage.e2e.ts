// Un graphique ou un tableau dans la conversation (spec 109) : quand il paraît, ce qu'il garde, ce
// qu'on y choisit.
import { rm } from "node:fs/promises";
import path from "node:path";
import type { Page } from "@playwright/test";
import type { AppelOutil, Scenario } from "./bac/fauxModele.ts";
import { envoyer, expect, messages, ouvrirProjet, saisie, test } from "./essai.ts";

const VILLES = "Chiffre d'affaires par ville, en euros";
const MOIS = "Chiffre d'affaires par mois, en euros";

const interroger = (id: string, sql: string, description: string): AppelOutil => ({
  nom: "interroger",
  args: { id, sql, description },
});
const parVille = interroger(
  "ca-par-ville",
  "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC",
  VILLES,
);
const parMois = interroger(
  "ca-par-mois",
  "SELECT date, sum(ca) AS ca FROM ventes GROUP BY date ORDER BY date",
  MOIS,
);
const afficher = (analyse: string, forme?: string): AppelOutil => ({
  nom: "afficher",
  args: { analyse, ...(forme ? { forme } : {}) },
});

const DEUX_CARTES: Scenario = {
  quand: "deux graphiques",
  etapes: [
    { outils: [parMois, parVille] },
    { outils: [afficher("ca-par-mois", "courbe"), afficher("ca-par-ville")] },
    { texte: "Les deux graphiques sont là." },
  ],
};
/** La réponse dure une dizaine de secondes après l'affichage. */
const PENDANT_LA_REPONSE: Scenario = {
  quand: "courbe pendant",
  etapes: [
    { outils: [parMois] },
    { outils: [afficher("ca-par-mois", "courbe")] },
    { pause: 90, texte: `Je commente la courbe, ${"un mot, ".repeat(50)}enfin.` },
  ],
};

const carte = (page: Page, titre: string) => messages(page).getByRole("figure", { name: titre });
const menu = (page: Page, titre: string) =>
  carte(page, titre).getByRole("button", { name: /^Forme : / });
const arreter = (page: Page) => page.getByRole("button", { name: "Arrêter" });

async function choisir(page: Page, titre: string, forme: string) {
  await menu(page, titre).click();
  await page.getByRole("menuitemradio", { name: forme, exact: true }).click();
  await expect(menu(page, titre)).toHaveAccessibleName(`Forme : ${forme}`);
}

test("la courbe se voit pendant que la réponse s'écrit, change de forme sans attendre, et reste", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([PENDANT_LA_REPONSE]);
  await ouvrirProjet(page, await client.exemple("Courbe pendant la réponse"));
  await saisie(page).fill("courbe pendant la réponse");
  await saisie(page).press("Enter");

  await expect(carte(page, MOIS).locator(".recharts-line")).toBeVisible();
  await expect(messages(page).getByText("Je commente la courbe")).toBeVisible();
  await choisir(page, MOIS, "Tableau");
  await expect(carte(page, MOIS).getByRole("row")).toHaveCount(25);
  await expect(arreter(page)).toBeVisible();

  await expect(messages(page).getByText("enfin.")).toBeVisible({ timeout: 20_000 });
  await expect(arreter(page)).toHaveCount(0);
  await expect(carte(page, MOIS).getByRole("table")).toBeVisible();
  // L'affichage n'est pas une étape de plus, et aucun support n'est composé.
  await expect(messages(page).getByText(/^Affichage :/)).toHaveCount(0);
  await expect(messages(page).getByText(/^Support :/)).toHaveCount(0);
});

test("la forme choisie est gardée après un rechargement, l'autre graphique ne bouge pas", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([DEUX_CARTES]);
  await ouvrirProjet(page, await client.exemple("Deux graphiques"));
  await envoyer(page, "deux graphiques", "Les deux graphiques sont là.");
  await expect(messages(page).getByText("2 requêtes")).toBeVisible();
  await expect(menu(page, VILLES)).toHaveAccessibleName("Forme : Barres");

  await choisir(page, VILLES, "Anneau");
  await expect(menu(page, VILLES)).toBeFocused();
  // La part de Lyon : seul l'anneau l'écrit.
  await expect(carte(page, VILLES).getByText(/^59,6\s%$/)).toBeVisible();

  await page.reload();
  await expect(menu(page, VILLES)).toHaveAccessibleName("Forme : Anneau");
  await expect(carte(page, VILLES).getByText(/^59,6\s%$/)).toBeVisible();
  await expect(menu(page, MOIS)).toHaveAccessibleName("Forme : Courbe");
  await expect(carte(page, MOIS).locator(".recharts-line")).toBeVisible();
});

// Spec 113 : un numéro de mois en première colonne, donc aucune période, et une estimation bornée.
const SUIVI = "Panier moyen selon le numéro du mois, en euros";
const BORNES = "Panier moyen par ville et son étendue, en euros";
const STATISTIQUES: Scenario = {
  quand: "analyse statistique",
  etapes: [
    {
      outils: [
        interroger(
          "panier-par-numero",
          "SELECT month(CAST(date AS DATE)) AS mois_de_suivi, avg(ca) AS moyen, " +
            "min(ca) AS moyen_bas, max(ca) AS moyen_haut FROM ventes GROUP BY 1 ORDER BY 1",
          SUIVI,
        ),
        interroger(
          "panier-borne",
          "SELECT ville, avg(ca) AS moyen, min(ca) AS moyen_bas, max(ca) AS moyen_haut " +
            "FROM ventes GROUP BY ville ORDER BY ville",
          BORNES,
        ),
      ],
    },
    { outils: [afficher("panier-par-numero", "courbe"), afficher("panier-borne")] },
    { texte: "La courbe et les intervalles sont là." },
  ],
};

test("une analyse sans date se montre en courbe avec sa bande, en escalier, et en intervalles", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([STATISTIQUES]);
  await ouvrirProjet(page, await client.exemple("Analyse statistique"));
  await envoyer(page, "analyse statistique", "La courbe et les intervalles sont là.");

  await expect(menu(page, SUIVI)).toHaveAccessibleName("Forme : Courbe");
  await expect(carte(page, SUIVI).locator(".recharts-area-area")).toBeVisible();
  await expect(carte(page, SUIVI).getByText("Mois de suivi")).toBeVisible();
  await expect(menu(page, BORNES)).toHaveAccessibleName("Forme : Intervalles");
  await expect(carte(page, BORNES).locator("[data-intervalle]")).toHaveCount(2);

  await choisir(page, SUIVI, "Escalier");
  await page.reload();
  await expect(menu(page, SUIVI)).toHaveAccessibleName("Forme : Escalier");
  await expect(carte(page, SUIVI).locator(".recharts-line")).toBeVisible();
  await expect(carte(page, BORNES).locator("[data-intervalle]")).toHaveCount(2);
});

test("une requête refaite sous le même nom laisse au premier tableau ses données", async ({
  page,
  client,
  bac,
}) => {
  const lyon = interroger(
    "ca-par-ville",
    "SELECT ville, sum(ca) AS ca FROM ventes WHERE ville = 'Lyon' GROUP BY ville",
    "Chiffre d'affaires de Lyon",
  );
  bac.modele.ajouter([
    {
      quand: "premier tableau",
      etapes: [
        { outils: [parVille] },
        { outils: [afficher("ca-par-ville", "tableau")] },
        { texte: "Premier tableau." },
      ],
    },
    {
      quand: "second tableau",
      etapes: [
        { outils: [lyon] },
        { outils: [afficher("ca-par-ville", "tableau")] },
        { texte: "Second tableau." },
      ],
    },
  ]);
  await ouvrirProjet(page, await client.exemple("Requête refaite"));
  await envoyer(page, "premier tableau", "Premier tableau.");
  await envoyer(page, "second tableau", "Second tableau.");

  for (const relu of [false, true]) {
    if (relu) await page.reload();
    await expect(carte(page, VILLES).getByRole("row")).toHaveText([/^Ville/, /^Lyon/, /^Nantes/]);
    await expect(carte(page, "Chiffre d'affaires de Lyon").getByRole("row")).toHaveText([
      /^Ville/,
      /^Lyon/,
    ]);
  }
});

test("une forme impossible est remplacée, et l'agent sait le dire", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([
    {
      quand: "camembert des mois",
      etapes: [
        { outils: [afficher("jamais-calculee")] },
        { outils: [parMois] },
        { outils: [afficher("ca-par-mois", "camembert")] },
        { texte: "Un camembert ne convient pas ici." },
      ],
    },
  ]);
  await ouvrirProjet(page, await client.exemple("Forme impossible"));
  await envoyer(page, "camembert des mois", "Un camembert ne convient pas ici.");

  await expect(menu(page, MOIS)).toHaveAccessibleName("Forme : Courbe");
  await expect(messages(page).getByText("Affichage : jamais-calculee")).toBeVisible();
  const recu = bac.modele
    .requetes()
    .at(-1)!
    .messages.filter((m) => m.role === "tool")
    .map((m) => m.texte);
  expect(recu.at(0)).toContain("n'a pas été calculée dans cette conversation");
  expect(recu.at(-1)).toContain("La forme demandée n'est pas possible");
  expect(recu.at(-1)).toContain("Formes possibles : courbe");
});

test("le réalisé et l'objectif se tracent sur un seul graphique, le taux à part", async ({
  page,
  client,
  bac,
}) => {
  const suivi = interroger(
    "suivi",
    "SELECT date AS mois, sum(ca) AS ca_realise_eur, 0.8 * sum(ca) AS objectif_eur, 125.0 AS atteinte_pct FROM ventes GROUP BY 1 ORDER BY 1",
    "CA réalisé et objectif par mois",
  );
  bac.modele.ajouter([
    {
      quand: "ca vs objectif",
      etapes: [
        { outils: [suivi] },
        { outils: [afficher("suivi", "courbe")] },
        { texte: "Le réalisé dépasse l'objectif." },
      ],
    },
  ]);
  await ouvrirProjet(page, await client.exemple("Réalisé et objectif"));
  await envoyer(page, "ca vs objectif", "Le réalisé dépasse l'objectif.");

  await expect(messages(page).getByRole("figure")).toHaveCount(1);
  await expect(
    carte(page, "CA réalisé et objectif par mois").locator(".recharts-line"),
  ).toHaveCount(2);
});

test("avec quatre autres onglets ouverts, un tour finit et ses graphiques se chargent", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([DEUX_CARTES]);
  const projet = await client.exemple("Plusieurs onglets");
  // Chaque conversation ouverte garde deux flux ; un navigateur en limite le nombre par adresse.
  for (let i = 0; i < 4; i += 1) {
    const autre = await page.context().newPage();
    await ouvrirProjet(autre, projet);
    await envoyer(autre, `bonjour ${i}`, "Que veux-tu regarder");
  }
  await ouvrirProjet(page, projet);
  await envoyer(page, "deux graphiques", "Les deux graphiques sont là.");

  await expect(carte(page, MOIS).locator(".recharts-line")).toBeVisible();
  await expect(menu(page, VILLES)).toBeVisible();
  await expect(messages(page).getByText("L'agent réfléchit")).toHaveCount(0);
});

test.describe("sans sous-noms de localhost", () => {
  test.use({ erreursAttendues: [/onglet-\w+\.localhost:\d+\/ok/] });

  test("la conversation passe par l'adresse commune", async ({ page, client }) => {
    await page.route(/\/\/onglet-/, (route) => route.abort());
    await ouvrirProjet(page, await client.exemple("Système sans sous-noms"));
    await envoyer(page, "bonjour", "Que veux-tu regarder");
  });
});

test("« Copier en CSV » copie les données de l'affichage", async ({
  page,
  client,
  bac,
  context,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  bac.modele.ajouter([DEUX_CARTES]);
  await ouvrirProjet(page, await client.exemple("Copie en CSV"));
  await envoyer(page, "deux graphiques", "Les deux graphiques sont là.");
  await carte(page, VILLES).getByRole("button", { name: "Copier en CSV" }).click();
  await expect(carte(page, VILLES).getByText("Copié")).toBeVisible();
  const copie = await page.evaluate(() => navigator.clipboard.readText());
  expect(copie.trim().split(/\r?\n/)).toEqual(["ville,ca", "Lyon,362730", "Nantes,246150"]);
});

test("une colonne marquée sensible après coup est masquée dans le graphique déjà montré", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([DEUX_CARTES]);
  const projet = await client.exemple("Colonne devenue sensible");
  await ouvrirProjet(page, projet);
  await envoyer(page, "deux graphiques", "Les deux graphiques sont là.");
  await expect(carte(page, VILLES)).toContainText("Lyon");

  const { contrats } = await client.lire<{
    contrats: Record<string, { contrat: { colonnes: { nom: string; sensible?: boolean }[] } }>;
  }>("ouvrir", { projet });
  const contrat = contrats["ventes"]!.contrat;
  for (const colonne of contrat.colonnes) colonne.sensible = colonne.nom === "ville";
  await client.action("definir_contrat", { projet, table: "ventes", contrat });
  await page.reload();

  await expect(carte(page, VILLES).getByRole("table")).toContainText("•••");
  await expect(carte(page, VILLES)).not.toContainText("Lyon");
  await expect(menu(page, VILLES)).toHaveCount(0);
  await expect(carte(page, MOIS).locator(".recharts-line")).toBeVisible();
});

test("un affichage perdu le dit à sa place, le reste de la conversation se lit", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([DEUX_CARTES]);
  const projet = await client.exemple("Affichage perdu");
  await ouvrirProjet(page, projet);
  await envoyer(page, "deux graphiques", "Les deux graphiques sont là.");
  await rm(path.join(bac.dossier, "donnees", "projets", projet, "affichages"), {
    recursive: true,
  });
  await page.reload();

  await expect(messages(page).getByRole("alert")).toHaveCount(2);
  await expect(messages(page).getByRole("alert").first()).toContainText("Affichage introuvable");
  await expect(messages(page).getByText("Les deux graphiques sont là.")).toBeVisible();
  await carte(page, "ca-par-mois").getByRole("button", { name: "Réessayer" }).click();
  await expect(messages(page).getByRole("alert")).toHaveCount(2);
});

test("la place est prise avant les données : rien ne bouge à leur arrivée", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([
    {
      quand: "sans saut",
      etapes: [
        { outils: [parMois, parVille] },
        {
          outils: [
            afficher("ca-par-mois", "courbe"),
            afficher("ca-par-mois", "tableau"),
            afficher("ca-par-ville", "tableau"),
          ],
        },
        { texte: "Trois affichages." },
      ],
    },
  ]);
  await ouvrirProjet(page, await client.exemple("Sans saut"));
  let ouvrir = () => {};
  const ouverte = new Promise<void>((suite) => (ouvrir = suite));
  await page.route("**/constat/projet/lecture", async (route) => {
    if (route.request().postData()?.includes("lire_affichage")) await ouverte;
    await route.continue();
  });
  await envoyer(page, "sans saut", "Trois affichages.");

  const figures = messages(page).getByRole("figure");
  await expect(figures).toHaveCount(3);
  const hauteurs = () =>
    figures.evaluateAll((liste) => liste.map((f) => Math.round(f.getBoundingClientRect().height)));
  const avant = await hauteurs();
  ouvrir();
  await expect(messages(page).getByRole("table")).toHaveCount(2);
  await expect(messages(page).locator(".recharts-line")).toBeVisible();
  expect(await hauteurs()).toEqual(avant);
});

test("dans une fenêtre étroite, la carte tient dans la conversation", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([DEUX_CARTES]);
  await page.setViewportSize({ width: 480, height: 900 });
  await ouvrirProjet(page, await client.exemple("Fenêtre étroite"));
  await envoyer(page, "deux graphiques", "Les deux graphiques sont là.");
  await choisir(page, VILLES, "Anneau");

  const depasse = await messages(page)
    .locator("..")
    .evaluate((e) => e.scrollWidth - e.clientWidth);
  expect(depasse).toBe(0);
  const cadre = await carte(page, VILLES).boundingBox();
  expect(cadre!.x + cadre!.width).toBeLessThanOrEqual(480);
});
