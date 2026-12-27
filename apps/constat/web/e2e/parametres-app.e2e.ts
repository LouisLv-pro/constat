// Fenêtre Paramètres, groupe de l'app (« Harnais »), palette de commandes et raccourcis. L'effet est lu
// dans les fichiers du poste, dans ce que le modèle a reçu, ou après un rechargement.
import { readFile } from "node:fs/promises";
import path from "node:path";
import type { Page } from "@playwright/test";
import type { ClientBac } from "./bac/client.ts";
import type { Bac } from "./bac/pile.ts";
import { envoyer, expect, messages, ouvrirProjet, saisie, test } from "./essai.ts";

const CLE_ETAT = "constat:interface:v1";
// Un défaut connu échoue vite : le bon comportement, lui, est immédiat.
const VITE = { timeout: 2_000 };

const fenetre = (page: Page) => page.getByRole("dialog", { name: "Paramètres", exact: true });
const onglet = (page: Page, nom: string) =>
  fenetre(page)
    .getByRole("navigation", { name: "Rubriques des paramètres" })
    .getByRole("button", { name: nom, exact: true });
const rubrique = (page: Page, nom: string) =>
  fenetre(page).getByRole("region", { name: nom, exact: true }).first();
const palette = (page: Page) => page.getByRole("dialog", { name: "Palette de commandes" });
const support = (page: Page) => page.getByRole("complementary", { name: "Support" });

/** Ouvre l'app sur un projet, puis les Paramètres sur une rubrique, comme au retour. */
async function ouvrirRubrique(page: Page, projet: string, id: string, titre: string) {
  await page.goto("/");
  await page.evaluate(
    ([cle, dernierProjet, derniereRubrique]) => {
      const etat = JSON.parse(localStorage.getItem(cle!) ?? "{}") as object;
      localStorage.setItem(
        cle!,
        JSON.stringify({ version: 1, ...etat, dernierProjet, derniereRubrique }),
      );
    },
    [CLE_ETAT, projet, id],
  );
  await page.reload();
  await expect(saisie(page)).toBeVisible();
  await page.getByRole("button", { name: "Paramètres" }).click();
  await expect(rubrique(page, titre)).toBeVisible();
  return rubrique(page, titre);
}

async function fermer(page: Page) {
  await fenetre(page).getByRole("button", { name: "Fermer" }).click();
  await expect(fenetre(page)).toBeHidden();
}

/** Confirme, puis attend la fin de la boîte : tant qu'elle est là, la fenêtre dessous est masquée. */
async function confirmer(page: Page, bouton: "Retirer" | "Supprimer") {
  const boite = page.getByRole("alertdialog");
  await boite.getByRole("button", { name: bouton }).click();
  await expect(boite).toBeHidden();
}

/** Ouvre la palette et cherche ; la ligne attendue est la première, déjà choisie. */
async function chercher(page: Page, requete: string, ligne: string | RegExp, delai = {}) {
  await page.keyboard.press("ControlOrMeta+k");
  await palette(page).getByRole("combobox").fill(requete);
  await expect(palette(page).getByRole("option", { name: ligne }).first()).toHaveAttribute(
    "aria-selected",
    "true",
    delai,
  );
}

async function parLaPalette(page: Page, requete: string, ligne: string | RegExp) {
  await chercher(page, requete, ligne);
  await page.keyboard.press("Enter");
  await expect(palette(page)).toBeHidden();
}

/** Zone nommée qui a le focus : la barre, la conversation, le support, ou rien. */
const zoneDuFocus = (page: Page) =>
  page.evaluate(
    () => document.activeElement?.closest("aside, section")?.getAttribute("aria-label") ?? null,
  );

const fichierDuPoste = (bac: Bac, ...chemin: string[]) =>
  readFile(path.join(bac.dossier, "donnees", ...chemin), "utf8").catch(() => "");
const absent = (client: ClientBac, projet: string, ...chemin: string[]) =>
  client.fichier(projet, ...chemin).then(
    () => false,
    () => true,
  );

const definirSkill = (client: ClientBac, projet: string, nom: string, consignes: string) =>
  client.action("definir_skill", {
    portee: "projet",
    projet,
    nom,
    description: `Skill ${nom}`,
    consignes,
  });
const definirAgent = (client: ClientBac, projet: string, nom: string) =>
  client.action("definir_agent", {
    portee: "projet",
    projet,
    nom,
    description: "Agent de l'essai",
    skill: "comparer",
    outils: ["interroger"],
  });

test.describe("Général", () => {
  test.afterEach(async ({ client }) => {
    await client.action("definir_reglages", { valeurs: { MODEL: "faux:scenario" } });
    for (const nom of ["BUDGET_COUT_PAR_FIL", "MAX_APPELS_MODELE_PAR_TOUR"])
      await client.action("retablir_reglage", { nom });
  });

  test("une borne franchie bloque l'enregistrement, une virgule passe, le défaut revient", async ({
    page,
    client,
    bac,
  }) => {
    const vue = await ouvrirRubrique(page, await client.exemple("Réglages"), "general", "Général");
    const budget = vue.getByLabel("Budget de coût par fil (dollars)", { exact: true });
    const enregistrer = vue.getByRole("button", { name: "Enregistrer", exact: true });
    await budget.fill("1 000,5");
    await expect(vue.getByText("Nombre entre 0,1 et 1 000.")).toBeVisible();
    await expect(enregistrer).toBeDisabled();

    await budget.fill("2,5");
    await enregistrer.click();
    await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
    expect(JSON.parse(await fichierDuPoste(bac, "reglages.json"))).toMatchObject({
      BUDGET_COUT_PAR_FIL: 2.5,
    });

    await vue
      .getByRole("button", { name: "Rétablir le défaut : Budget de coût par fil (dollars)" })
      .click();
    await expect(budget).toHaveValue("5");
    expect(await fichierDuPoste(bac, "reglages.json")).not.toContain("BUDGET_COUT_PAR_FIL");
  });

  test("modèle et plafond enregistrés valent dès le message suivant", async ({
    page,
    client,
    bac,
  }) => {
    const vue = await ouvrirRubrique(
      page,
      await client.exemple("Réglages vivants"),
      "general",
      "Général",
    );
    await vue.getByRole("combobox", { name: "Modèle par défaut" }).click();
    await page.getByRole("option", { name: /^Faux modèle bis/ }).click();
    await vue.getByLabel("Appels du modèle par tour (maximum)", { exact: true }).fill("1");
    await vue.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
    await fermer(page);

    const avant = bac.modele.requetes().length;
    // Le scénario demande un outil, puis un second appel : le plafond d'un appel l'en empêche.
    await envoyer(page, "Donne les ventes par ville", "Je regarde les villes.");
    const recues = bac.modele.requetes().slice(avant);
    expect(recues.map((r) => r.modele)).toEqual(["scenario-bis"]);
  });
});

test.describe("Fournisseurs", () => {
  const PROXY = "proxy-d-equipe";

  /** Un fournisseur compatible déjà branché, sans passer par la boîte. */
  const brancher = (client: ClientBac, adresse: string) =>
    client.action("ajouter_fournisseur", {
      id: PROXY,
      nom: "Proxy d'équipe",
      adresse,
      cle_requise: false,
    });
  const carte = (page: Page) =>
    rubrique(page, "Fournisseurs").getByRole("button", { name: /^Proxy d'équipe/ });
  const connexion = (page: Page) =>
    fenetre(page).getByRole("region", { name: "Connexion de Proxy d'équipe" });
  const MUET = "http://127.0.0.1:9/v1";

  test.afterEach(({ client }) =>
    client.action("retirer_fournisseur", { id: PROXY }).catch(() => undefined),
  );

  test("essayer, brancher, activer un modèle, s'en servir, puis retirer le fournisseur", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Fournisseur ajouté");
    const vue = await ouvrirRubrique(page, projet, "fournisseurs", "Fournisseurs");
    await vue.getByRole("button", { name: "Ajouter un fournisseur" }).click();
    await page.getByRole("button", { name: /^Compatible OpenAI/ }).click();
    const boite = page.getByRole("dialog", { name: "Compatible OpenAI" });
    await boite.getByLabel("Nom").fill("Proxy d'équipe");
    await expect(boite.getByLabel("Identifiant")).toHaveValue(PROXY);
    await boite.getByLabel("Adresse").fill(`${bac.faux}/v1`);
    await boite.getByRole("button", { name: "Tester" }).click();
    await expect(boite.getByRole("status")).toHaveText("Connexion réussie : 2 modèles");
    expect(await fichierDuPoste(bac, "fournisseurs.json")).not.toContain(PROXY);

    await boite.getByRole("button", { name: "Enregistrer" }).click();
    await expect(carte(page)).toHaveAttribute("aria-expanded", "true");
    await vue.getByRole("checkbox", { name: "Actif : scenario-bis" }).click();
    await expect(carte(page)).toContainText("1 modèle actif");

    await onglet(page, "Modèles").click();
    const modeles = rubrique(page, "Modèles");
    await modeles.getByRole("combobox", { name: "Modèle du projet Fournisseur ajouté" }).click();
    await page.getByRole("option", { name: "scenario-bis" }).click();
    await expect(modeles.getByText("Enregistré", { exact: true })).toBeVisible();
    await fermer(page);
    await envoyer(page, "bonjour", "Bonjour. Que veux-tu regarder");
    expect(bac.modele.requetes().at(-1)?.modele).toBe("scenario-bis");

    await page.getByRole("button", { name: "Paramètres" }).click();
    await onglet(page, "Fournisseurs").click();
    await carte(page).click();
    await vue.getByRole("button", { name: "Retirer le fournisseur" }).click();
    await confirmer(page, "Retirer");
    await expect(carte(page)).toHaveCount(0);
    expect(await fichierDuPoste(bac, "fournisseurs.json")).not.toContain(PROXY);
    expect(await client.action<string[]>("modeles_permis")).not.toContain(`${PROXY}:scenario-bis`);
  });

  test.describe("adresse refusée", () => {
    test.use({ erreursAttendues: [/422/] });

    test("l'essai distingue une adresse refusée d'un serveur muet, et ne garde rien", async ({
      page,
      client,
      bac,
    }) => {
      const projet = await client.exemple("Essai raté");
      const vue = await ouvrirRubrique(page, projet, "fournisseurs", "Fournisseurs");
      await vue.getByRole("button", { name: "Ajouter un fournisseur" }).click();
      await page.getByRole("button", { name: /^Compatible OpenAI/ }).click();
      const boite = page.getByRole("dialog", { name: "Compatible OpenAI" });
      await boite.getByLabel("Nom").fill("Proxy d'équipe");
      await boite.getByLabel("Adresse").fill("ftp://serveur");
      await boite.getByRole("button", { name: "Tester" }).click();
      await expect(boite.getByRole("alert")).toContainText("Adresse refusée");
      await boite.getByLabel("Adresse").fill(MUET);
      await boite.getByRole("button", { name: "Tester" }).click();
      await expect(boite.getByRole("alert")).toContainText("Fournisseur injoignable");

      // Échap ne ferme que la boîte ; rouverte, elle repart de zéro.
      await page.keyboard.press("Escape");
      await expect(boite).toBeHidden();
      await vue.getByRole("button", { name: "Ajouter un fournisseur" }).click();
      await page.getByRole("button", { name: /^Compatible OpenAI/ }).click();
      await expect(boite.getByLabel("Adresse")).toHaveValue("");
      expect(await fichierDuPoste(bac, "fournisseurs.json")).not.toContain(PROXY);
    });
  });

  test("« Tester » essaie l'adresse affichée dans la carte", async ({ page, client, bac }) => {
    await brancher(client, MUET);
    const projet = await client.exemple("Adresse corrigée");
    await ouvrirRubrique(page, projet, "fournisseurs", "Fournisseurs");
    await carte(page).click();
    await connexion(page).getByLabel("Adresse").fill(`${bac.faux}/v1`);
    const tester = connexion(page).getByRole("button", { name: "Tester", exact: true });
    // Attendre l'enregistrement de l'adresse avant de permettre l'essai serait juste aussi.
    if (await tester.isDisabled()) return;
    await tester.click();
    await expect(carte(page)).not.toContainText(/Non testée|Test en cours/);
    await expect(carte(page)).toContainText("Prête", VITE);
  });

  test("une adresse modifiée et pas enregistrée se défend à la fermeture", async ({
    page,
    client,
    bac,
  }) => {
    await brancher(client, MUET);
    await ouvrirRubrique(
      page,
      await client.exemple("Adresse gardée"),
      "fournisseurs",
      "Fournisseurs",
    );
    await carte(page).click();
    await connexion(page).getByLabel("Adresse").fill(`${bac.faux}/v1`);
    await page.keyboard.press("Escape");
    const boite = page.getByRole("alertdialog", { name: "Modifications non enregistrées" });
    await boite.getByRole("button", { name: "Enregistrer" }).click();
    await expect(fenetre(page)).toBeHidden();
    expect(await fichierDuPoste(bac, "fournisseurs.json")).toContain(`${bac.faux}/v1`);
  });

  test("le résultat d'un essai part avec l'adresse essayée, et la boîte rend le focus", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Essai d'une adresse");
    const vue = await ouvrirRubrique(page, projet, "fournisseurs", "Fournisseurs");
    const ajouter = vue.getByRole("button", { name: "Ajouter un fournisseur" });
    await ajouter.click();
    await page.getByRole("button", { name: /^Compatible OpenAI/ }).click();
    const boite = page.getByRole("dialog", { name: "Compatible OpenAI" });
    await boite.getByLabel("Adresse").fill(`${bac.faux}/v1`);
    await boite.getByRole("button", { name: "Tester" }).click();
    await expect(boite.getByRole("status")).toHaveText("Connexion réussie : 2 modèles");
    await boite.getByLabel("Adresse").fill(MUET);
    await expect(boite.getByRole("status")).toHaveCount(0, VITE);
    await page.keyboard.press("Escape");
    await expect(boite).toBeHidden();
    await expect(ajouter).toBeFocused(VITE);
  });

  test("le nombre de modèles d'une carte reste à gauche du chevron", async ({
    page,
    client,
    bac,
  }) => {
    await brancher(client, MUET);
    const cle = `${bac.agent}/constat/cles/CONSTAT_CLE_PROXY_D_EQUIPE`;
    await fetch(cle, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ valeur: "cle-factice-abcd1234" }),
    });
    try {
      await client.action("catalogue_fournisseur", { fournisseur: PROXY, actualiser: true });
      const projet = await client.exemple("Carte pleine");
      await ouvrirRubrique(page, projet, "fournisseurs", "Fournisseurs");
      await expect(carte(page)).toContainText("vérifie qu'il tourne");
      const compte = await carte(page).getByText("aucun modèle actif").boundingBox();
      const chevron = await carte(page).locator("svg").last().boundingBox();
      expect(compte!.x + compte!.width).toBeLessThanOrEqual(chevron!.x);
    } finally {
      await fetch(cle, { method: "DELETE" });
    }
  });

  test("les modèles d'une connexion déclarée par fichier sont cochés quand ils sont actifs", async ({
    page,
    client,
  }) => {
    await client.action("catalogue_fournisseur", { fournisseur: "faux", actualiser: true });
    const projet = await client.exemple("Connexion déclarée");
    const vue = await ouvrirRubrique(page, projet, "fournisseurs", "Fournisseurs");
    const faux = vue.getByRole("button", { name: /^faux/ });
    await expect(faux).toContainText("2 modèles actifs");
    await faux.click();
    await expect(vue.getByRole("checkbox", { name: "Actif : scenario-bis" })).toBeChecked(VITE);
  });
});

test.describe("Services", () => {
  test.use({ erreursAttendues: [/422/] });
  test.afterEach(async ({ bac }) => {
    await fetch(`${bac.agent}/constat/cles/LANGSMITH_API_KEY`, { method: "DELETE" });
    await fetch(`${bac.agent}/constat/langsmith/region`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ region: "us" }),
    });
  });

  test("la région LangSmith se choisit à côté de la clé, sert tout de suite et se retrouve", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Région LangSmith");
    const vue = await ouvrirRubrique(page, projet, "cles", "Services");
    const ligne = vue.getByRole("listitem").filter({ hasText: "LANGSMITH_API_KEY" });
    const region = ligne.getByRole("combobox", { name: "Région du compte" });
    const traces = async () =>
      (await client.lire<{ id: string; etat: string }[]>("diagnostiquer")).find(
        (c) => c.id === "traces",
      )?.etat;
    await expect(region).toHaveText("États-Unis");

    // La clé d'un compte européen, enregistrée d'abord : refusée, et l'app le dit partout.
    await ligne.getByRole("button", { name: "Ajouter LANGSMITH_API_KEY" }).click();
    await ligne.getByLabel("Valeur de LANGSMITH_API_KEY").fill("cle-europe-abcd1234");
    await page.keyboard.press("Enter");
    await expect(ligne.getByRole("status")).toContainText("LangSmith refuse cette clé");
    expect(await traces()).toBe("attention");

    await region.click();
    await page.getByRole("option", { name: "Europe" }).click();
    await expect(ligne.getByRole("status")).toHaveText("LangSmith accepte cette clé.");
    await expect(ligne.getByRole("link", { name: "eu.smith.langchain.com" })).toBeVisible();
    expect(await traces()).toBe("ok");
    const fichier = path.join(bac.dossier, "donnees", "langsmith.json");
    expect(JSON.parse(await readFile(fichier, "utf8"))).toEqual({ region: "eu" });

    await page.reload();
    await page.getByRole("button", { name: "Paramètres" }).click();
    await expect(region).toHaveText("Europe");
    await expect(ligne.getByRole("status")).toHaveText("LangSmith accepte cette clé.");
  });

  test("une clé ne se relit que par sa fin, survit au rechargement, puis se retire", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Clé de service");
    const vue = await ouvrirRubrique(page, projet, "cles", "Services");
    const champ = vue.getByLabel("Valeur de LANGSMITH_API_KEY");
    await vue.getByRole("button", { name: "Ajouter LANGSMITH_API_KEY" }).click();
    await expect(champ).toHaveAttribute("type", "password");
    await champ.fill("courte");
    await champ.press("Enter");
    await expect(vue.getByRole("alert")).toContainText("8 à 512 caractères");
    await expect(champ).toHaveValue("");

    const valeur = "cle-factice-abcd1234";
    await champ.fill(valeur);
    await champ.press("Enter");
    const ligne = vue.getByRole("listitem").filter({ hasText: "LANGSMITH_API_KEY" });
    await expect(ligne).toContainText("…1234");
    expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(valeur);
    expect(JSON.stringify(await client.lire("reglages"))).not.toContain(valeur);

    await page.reload();
    await page.getByRole("button", { name: "Paramètres" }).click();
    await expect(ligne).toContainText("…1234");
    await vue.getByRole("button", { name: "Retirer LANGSMITH_API_KEY" }).click();
    await confirmer(page, "Retirer");
    await expect(ligne).toContainText("absente");
  });
});

test("l'usage compte le tour qui vient de finir et suit la période choisie", async ({
  page,
  client,
}) => {
  const projet = await client.exemple("Projet compté");
  await client.demander(projet, "bonjour");
  const vue = await ouvrirRubrique(page, projet, "usage", "Usage et coût");
  // Un appel, 1 200 tokens en entrée, 40 en sortie : ce que rend le faux modèle.
  // Le nom entier : `exemple-ventes-2` est aussi le début de `exemple-ventes-21`.
  const ligne = vue.getByRole("row").filter({ has: page.getByText(projet, { exact: true }) });
  await expect(ligne).toContainText(/1\s*1\s200\s*0\s*40/);

  await vue.getByLabel("Du", { exact: true }).fill("2020-01-01");
  await vue.getByLabel("Au", { exact: true }).fill("2020-01-31");
  await expect(vue.getByText("Aucune donnée sur cette période.")).toHaveCount(4);
  await vue.getByLabel("Au", { exact: true }).fill("2019-12-31");
  await expect(vue.getByRole("alert")).toContainText("doit précéder");
  await vue.getByRole("button", { name: "7 jours" }).click();
  await expect(ligne).toBeVisible();
});

test.describe("Skills", () => {
  const COMMUN = "methode-commune";
  test.afterEach(({ client }) =>
    client.action("supprimer_skill", { portee: "global", nom: COMMUN }).catch(() => undefined),
  );

  test("un skill de tous les projets guide l'agent, se coupe pour un projet, puis disparaît", async ({
    page,
    client,
    bac,
  }) => {
    const autre = await client.exemple("Autre projet du skill");
    const projet = await client.exemple("Projet du skill");
    const vue = await ouvrirRubrique(page, projet, "skills", "Skills");
    await vue.getByRole("button", { name: "Nouveau skill" }).click();
    const fiche = vue.getByRole("form", { name: "Nouveau skill" });
    await expect(fiche.getByLabel("Nom")).toBeFocused();
    await fiche.getByLabel("Tous les projets").check();
    await fiche.getByLabel("Nom").fill(COMMUN);
    await fiche.getByLabel("Description").fill("Compare à l'an dernier : écart et part");
    await fiche.getByLabel("Consignes").fill("Compare toujours à l'année précédente.");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    const ligne = vue.getByRole("listitem").filter({ hasText: `/${COMMUN}` });
    await expect(ligne).toContainText("global");
    await fermer(page);

    await envoyer(page, `/${COMMUN} bonjour`, "Bonjour. Que veux-tu regarder");
    expect(JSON.stringify(bac.modele.requetes().at(-1))).toContain(
      "Compare toujours à l'année précédente.",
    );

    await page.getByRole("button", { name: "Paramètres" }).click();
    const actif = vue.getByRole("switch", { name: `Activer /${COMMUN} pour ce projet` });
    await actif.click();
    await expect(actif).not.toBeChecked();
    const etat = async (id: string) =>
      (await client.lire<{ nom: string; actif: boolean }[]>("lister_skills", { projet: id })).find(
        (s) => s.nom === COMMUN,
      )?.actif;
    expect(await etat(projet)).toBe(false);
    expect(await etat(autre)).toBe(true);

    await vue.getByRole("button", { name: `Supprimer /${COMMUN}` }).click();
    await confirmer(page, "Supprimer");
    await expect(ligne).toHaveCount(0);
    expect(await fichierDuPoste(bac, "skills", `${COMMUN}.md`)).toBe("");
  });

  test("ouvrir un autre skill ne jette pas les consignes en cours de saisie", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Brouillon de skill");
    const vue = await ouvrirRubrique(page, projet, "skills", "Skills");
    await vue.getByRole("button", { name: "Nouveau skill" }).click();
    await vue.getByLabel("Consignes").fill("Une longue méthode écrite à la main.");
    await vue.getByRole("button", { name: /^\/comparer/ }).click();
    await expect(
      page.getByRole("alertdialog", { name: "Modifications non enregistrées" }),
    ).toBeVisible(VITE);
  });

  test("après « Abandonner », le focus va au formulaire qui s'ouvre", async ({ page, client }) => {
    const projet = await client.exemple("Focus après la garde");
    const vue = await ouvrirRubrique(page, projet, "skills", "Skills");
    const nom = vue.getByLabel("Nom");
    const nouveau = vue.getByRole("button", { name: "Nouveau skill" });
    await nouveau.click();
    await nom.fill("mensuel");
    await nouveau.click();
    const boite = page.getByRole("alertdialog", { name: "Modifications non enregistrées" });
    await boite.getByRole("button", { name: "Abandonner" }).click();
    await expect(boite).toHaveCount(0);
    await expect(nom).toHaveValue("");
    await expect(nom).toBeFocused();
  });

  test("« Nouveau skill » n'écrase pas un skill qui porte déjà ce nom", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Nom déjà pris");
    await definirSkill(client, projet, "mensuel", "Consignes d'origine.");
    const vue = await ouvrirRubrique(page, projet, "skills", "Skills");
    await vue.getByRole("button", { name: "Nouveau skill" }).click();
    const fiche = vue.getByRole("form", { name: "Nouveau skill" });
    await fiche.getByLabel("Nom").fill("mensuel");
    await fiche.getByLabel("Description").fill("Un autre skill");
    await fiche.getByLabel("Consignes").fill("Autres consignes.");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(
      vue.getByText("Enregistré", { exact: true }).or(vue.getByRole("alert")),
    ).toBeVisible();
    expect(await client.fichier(projet, "skills", "mensuel.md")).toContain("Consignes d'origine.");
  });

  test("le refus d'un skill se voit sans défiler et ne marque que le nom, sa réussite aussi", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Nom réservé");
    const vue = await ouvrirRubrique(page, projet, "skills", "Skills");
    await vue.getByRole("button", { name: "Nouveau skill" }).click();
    const fiche = vue.getByRole("form", { name: "Nouveau skill" });
    await fiche.getByLabel("Nom").fill("usage");
    await fiche.getByLabel("Description").fill("Un nom réservé");
    await fiche.getByLabel("Consignes").fill("Réponds court.");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(fiche.getByRole("alert")).toContainText("réservé", VITE);
    await expect(fiche.getByRole("alert")).toBeInViewport({ ratio: 1 });
    await expect(fiche.getByLabel("Nom")).toHaveAttribute("aria-invalid", "true");
    await expect(fiche.getByLabel("Description")).toHaveAttribute("aria-invalid", "false");
    await fiche.getByLabel("Nom").fill("mon-usage");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(vue.getByText("Enregistré", { exact: true })).toBeInViewport({ ratio: 1 });
  });

  test("couper un skill au clavier garde le focus sur sa case", async ({ page, client }) => {
    const projet = await client.exemple("Skill coupé au clavier");
    const vue = await ouvrirRubrique(page, projet, "skills", "Skills");
    const actif = vue.getByRole("switch", { name: "Activer /bilan pour ce projet" });
    await actif.focus();
    await page.keyboard.press("Space");
    await expect(actif).not.toBeChecked();
    await expect(actif).toBeFocused(VITE);
  });

  test("la palette propose un skill dès sa création", async ({ page, client }) => {
    const projet = await client.exemple("Skill dans la palette");
    const vue = await ouvrirRubrique(page, projet, "skills", "Skills");
    await vue.getByRole("button", { name: "Nouveau skill" }).click();
    await vue.getByLabel("Nom").fill("tout-neuf");
    await vue.getByLabel("Description").fill("Créé à l'instant");
    await vue.getByLabel("Consignes").fill("Réponds court.");
    await vue.getByRole("button", { name: "Enregistrer" }).click();
    await expect(vue.getByText("Enregistré", { exact: true })).toBeVisible();
    await fermer(page);
    await chercher(page, "tout-neuf", /^\/tout-neuf/, VITE);
  });
});

test.describe("Agents", () => {
  test("un agent se crée, se modifie et se supprime", async ({ page, client }) => {
    const projet = await client.exemple("Agents du projet");
    const vue = await ouvrirRubrique(page, projet, "agents", "Agents");
    await vue.getByRole("button", { name: "Nouvel agent" }).click();
    const creation = vue.getByRole("form", { name: "Nouvel agent" });
    await creation.getByLabel("Nom").fill("sobre");
    await creation.getByLabel("Description").fill("Interroge, sans composer");
    await creation.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(vue.getByRole("alert")).toContainText("Choisis un skill");
    await creation.getByRole("combobox", { name: "Skill" }).click();
    await page.getByRole("option", { name: "/comparer" }).click();
    await creation.getByRole("combobox", { name: "Modèle" }).click();
    await page.getByRole("option", { name: "Faux modèle bis" }).click();
    await creation.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(creation).toHaveCount(0);
    const lu = async () =>
      JSON.parse(await client.fichier(projet, "agents", "sobre.json")) as Record<string, unknown>;
    expect(await lu()).toMatchObject({
      skill: "comparer",
      outils: ["interroger"],
      modele: "faux:scenario-bis",
    });

    await vue.getByRole("button", { name: "Modifier l'agent sobre" }).click();
    const edition = vue.getByRole("form", { name: "Modifier l'agent sobre" });
    await expect(edition.getByLabel("Nom")).toBeDisabled();
    await edition.getByLabel(/^Composer un support/).check();
    await edition.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(edition).toHaveCount(0);
    expect(await lu()).toMatchObject({ outils: ["interroger", "composer_support"] });

    await vue.getByRole("button", { name: "Supprimer l'agent sobre" }).click();
    await confirmer(page, "Supprimer");
    await expect(vue.getByText("Aucun agent :")).toBeVisible();
    expect(await absent(client, projet, "agents", "sobre.json")).toBe(true);
  });

  test("un agent en cours de saisie ne s'écrase pas, ne se perd pas, et son refus se voit", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Agent déjà pris");
    await definirAgent(client, projet, "sobre");
    const avant = await client.fichier(projet, "agents", "sobre.json");
    const vue = await ouvrirRubrique(page, projet, "agents", "Agents");
    await vue.getByRole("button", { name: "Nouvel agent" }).click();
    const creation = vue.getByRole("form", { name: "Nouvel agent" });
    const enregistrer = creation.getByRole("button", { name: "Enregistrer", exact: true });
    await creation.getByLabel("Nom").fill("sobre");
    await creation.getByLabel("Description").fill("Un autre agent");
    await enregistrer.click();
    await expect(creation.getByRole("alert")).toBeInViewport({ ratio: 1, ...VITE });
    const skill = creation.getByRole("combobox", { name: "Skill" });
    await expect(skill).toHaveAttribute("aria-invalid", "true");
    await expect(creation.getByLabel("Nom")).toHaveAttribute("aria-invalid", "false");

    await skill.click();
    await page.getByRole("option", { name: "/bilan" }).click();
    await enregistrer.click();
    await expect(creation.getByRole("alert")).toContainText("déjà pris");
    expect(await client.fichier(projet, "agents", "sobre.json")).toBe(avant);

    await vue.getByRole("button", { name: "Modifier l'agent sobre" }).click();
    const boite = page.getByRole("alertdialog", { name: "Modifications non enregistrées" });
    await boite.getByRole("button", { name: "Annuler" }).click();
    await expect(creation.getByLabel("Description")).toHaveValue("Un autre agent");
    await vue.getByRole("button", { name: "Modifier l'agent sobre" }).click();
    await boite.getByRole("button", { name: "Enregistrer" }).click();
    await expect(boite).toBeHidden();
    await expect(vue.getByRole("heading", { name: "Agents", exact: true })).toBeFocused();
    await expect(creation.getByRole("alert")).toBeInViewport({ ratio: 1, ...VITE });
  });

  test("supprimer l'agent en cours de modification ferme son formulaire", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Agent supprimé");
    await definirAgent(client, projet, "ephemere");
    const vue = await ouvrirRubrique(page, projet, "agents", "Agents");
    await vue.getByRole("button", { name: "Modifier l'agent ephemere" }).click();
    await vue.getByRole("button", { name: "Supprimer l'agent ephemere" }).click();
    await confirmer(page, "Supprimer");
    await expect(vue.getByText("Aucun agent :")).toBeVisible();
    await expect(vue.getByRole("form", { name: "Modifier l'agent ephemere" })).toHaveCount(0, VITE);
  });
});

test("le thème choisi tient au rechargement, « Selon le système » suit le poste", async ({
  page,
  client,
}) => {
  const racine = page.locator("html");
  await page.emulateMedia({ colorScheme: "light" });
  const projet = await client.exemple("Thème");
  const vue = await ouvrirRubrique(page, projet, "apparence", "Apparence");
  await vue.getByRole("radio", { name: /^Sombre/ }).check();
  await expect(racine).toHaveClass(/\bdark\b/);
  await page.reload();
  await expect(saisie(page)).toBeVisible();
  await expect(racine).toHaveClass(/\bdark\b/);

  await page.getByRole("button", { name: "Paramètres" }).click();
  await vue.getByRole("radio", { name: /^Selon le système/ }).check();
  await expect(racine).not.toHaveClass(/\bdark\b/);
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(racine).toHaveClass(/\bdark\b/);
  await vue.getByRole("radio", { name: /^Clair/ }).check();
  await expect(racine).not.toHaveClass(/\bdark\b/);
});

test("« À propos » ouvert pendant un tour ne retient pas les autres rubriques", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([
    {
      quand: "sans te presser",
      etapes: [{ texte: "un deux trois quatre cinq six sept huit neuf dix", pause: 500 }],
    },
  ]);
  const projet = await client.exemple("Tour en cours");
  const vue = await ouvrirRubrique(page, projet, "a-propos", "À propos");
  await expect(vue.getByRole("button", { name: "Copier le diagnostic" })).toBeEnabled();
  await fermer(page);
  await saisie(page).fill("Réponds sans te presser");
  await saisie(page).press("Enter");
  const arreter = page.getByRole("button", { name: "Arrêter", includeHidden: true });
  await expect(arreter).toBeVisible();
  try {
    await page.getByRole("button", { name: "Paramètres" }).click();
    await expect(vue.getByText("langgraph", { exact: true })).toBeVisible();
    await onglet(page, "Skills").click();
    await expect(rubrique(page, "Skills").getByRole("list", { name: "Skills" })).toBeVisible(VITE);
  } finally {
    await expect(arreter).toHaveCount(0);
  }
});

test.describe("Palette et raccourcis", () => {
  test("la palette ignore les accents, ouvre une rubrique, et Échap rend la saisie", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Palette au clavier"));
    await saisie(page).fill("Une question commencée");
    await parLaPalette(page, "memoire", /^Mémoire/);
    await expect(rubrique(page, "Mémoire")).toBeVisible();
    await page.keyboard.press("Escape");
    // La fenêtre rend le focus à la roue juste après sa fermeture : l'attendre avant de le déplacer.
    await expect(page.getByRole("button", { name: "Paramètres" })).toBeFocused();

    await saisie(page).focus();
    await page.keyboard.press("ControlOrMeta+k");
    await palette(page).getByRole("combobox").fill("introuvable à coup sûr");
    await expect(palette(page).getByText(/^Aucun résultat pour/)).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(saisie(page)).toBeFocused();
    await expect(saisie(page)).toHaveValue("Une question commencée");
  });

  test("l'exemple riche demandé à la palette ne ferme pas le projet ouvert entre-temps", async ({
    page,
    client,
    bac,
  }) => {
    const depart = await client.exemple("Départ de la palette");
    const choisi = await client.exemple("Choisi pendant la création");
    // La vraie création dure 20 s : l'exemple simple, retardé, la remplace.
    await page.route(`${bac.agent}/runs/wait`, async (route) => {
      const corps = route.request().postData() ?? "";
      if (!corps.includes("creer_exemple_riche")) return route.continue();
      await new Promise((suite) => setTimeout(suite, 1500));
      await route.continue({ postData: corps.replace("creer_exemple_riche", "creer_exemple") });
    });
    await ouvrirProjet(page, depart);
    await parLaPalette(page, "exemple riche", /exemple riche/i);
    await page.getByRole("button", { name: "Projets", exact: true }).click();
    await page.locator(`[data-ligne="${choisi}"]`).click();
    const titre = page
      .getByRole("complementary", { name: "Projet" })
      .getByRole("heading", { name: "Choisi pendant la création" });
    await expect(titre).toBeVisible();
    await expect(
      page.getByRole("status").filter({ hasText: /Exemple : ventes.* créé/ }),
    ).toBeVisible();
    await expect(titre).toBeVisible();
  });

  test("« ? » s'écrit dans la saisie, ouvre l'aide ailleurs, et rien ne traverse une boîte", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Raccourcis");
    await ouvrirProjet(page, projet);
    await saisie(page).press("?");
    await expect(saisie(page)).toHaveValue("?");
    await saisie(page).blur();
    await page.keyboard.press("?");
    const aide = page.getByRole("dialog", { name: "Raccourcis clavier" });
    await expect(aide.getByRole("listitem").filter({ hasText: "palette" })).toBeVisible();
    await page.keyboard.press("ControlOrMeta+,");
    await page.keyboard.press("ControlOrMeta+k");
    await expect(page.getByRole("dialog")).toHaveCount(1);
    await page.keyboard.press("Escape");
    await expect(aide).toBeHidden();

    const choix = page.waitForEvent("filechooser");
    await page.keyboard.press("ControlOrMeta+u");
    await (
      await choix
    ).setFiles({
      name: "magasins.csv",
      mimeType: "text/csv",
      buffer: Buffer.from("magasin,ca\nNord,10\nSud,20\n"),
    });
    await expect
      .poll(async () =>
        (await client.lire<{ sources: { table: string }[] }>("ouvrir", { projet })).sources.map(
          (s) => s.table,
        ),
      )
      .toContain("magasins");
  });

  test("les raccourcis du support changent de version et ouvrent ses preuves", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Support au clavier");
    const { fil } = await client.demander(projet, "Fais un support");
    await client.demander(projet, "Fais un support", fil);
    await ouvrirProjet(page, projet);
    await parLaPalette(page, "boutiques", /^Ventes des boutiques/);
    await expect(support(page).getByText(/^v2/)).toBeVisible();
    await saisie(page).focus();
    await page.keyboard.press("ControlOrMeta+BracketLeft");
    await expect(support(page).getByText(/^v1/)).toBeVisible();
    await page.keyboard.press("ControlOrMeta+BracketRight");
    await expect(support(page).getByText(/^v2/)).toBeVisible();
    await page.keyboard.press("ControlOrMeta+Shift+p");
    await expect(support(page).getByText("Chiffres par diapositive")).toBeVisible();
  });

  test("F6 quitte la saisie pour la barre du projet", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Zones"));
    await saisie(page).focus();
    await page.keyboard.press("F6");
    await expect.poll(() => zoneDuFocus(page), VITE).toBe("Projet");
  });

  test("F6 et ⇧F6 font le tour des zones et reviennent à la saisie", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Tour des zones"));
    await saisie(page).focus();
    for (const [touche, zones] of [
      ["F6", ["Projet", "Conversation"]],
      ["Shift+F6", ["Conversation", "Projet"]],
    ] as const) {
      for (const zone of zones) {
        await page.keyboard.press(touche);
        await expect(saisie(page)).not.toBeFocused(VITE);
        await expect.poll(() => zoneDuFocus(page), VITE).toBe(zone);
      }
      await page.keyboard.press(touche);
      await expect(saisie(page)).toBeFocused(VITE);
    }
  });

  test("après une commande de la palette, on reprend où l'on était", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Retour de la palette"));
    await envoyer(page, "bonjour", "Bonjour. Que veux-tu regarder");
    await saisie(page).focus();
    await parLaPalette(page, "résumer les étapes", /^Montrer ou résumer/);
    await expect(saisie(page)).toBeFocused(VITE);
    await parLaPalette(page, "aide des raccourcis", /^Afficher l'aide/);
    await expect(page.getByRole("dialog", { name: "Raccourcis clavier" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(saisie(page)).toBeFocused(VITE);
    await saisie(page).blur();
    await parLaPalette(page, "reprendre le dernier", /^Reprendre le dernier message/);
    await expect(saisie(page)).toHaveValue("bonjour");
    await expect(saisie(page)).toBeFocused(VITE);
  });

  test("« Aller à la zone précédente » dans la palette place le focus", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Zones par la palette"));
    await saisie(page).focus();
    await parLaPalette(page, "zone précédente", /^Aller à la zone précédente/);
    await expect.poll(() => zoneDuFocus(page), VITE).toBe("Conversation");
  });

  test("« clés » dans la palette mène aux clés", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Clés par la palette"));
    await chercher(page, "clés", /^(Fournisseurs|Services)/, VITE);
  });

  test("choisir une source dans la palette ouvre cette source", async ({ page, client }) => {
    const projet = await client.projetAvec("Deux sources", "alpha.csv", "ville,ca\nLyon,3\n");
    await client.action("ajouter_source", {
      projet,
      nom_fichier: "zeta.csv",
      contenu_b64: Buffer.from("ville,ca\nNantes,4\n").toString("base64"),
    });
    await ouvrirProjet(page, projet);
    await parLaPalette(page, "zeta", /^zeta/);
    const vue = rubrique(page, "Données");
    await expect(vue.getByText(/^Complétude/).locator("..")).toContainText("zeta", VITE);
  });

  test("choisir un document dans la palette ouvre sa fiche", async ({ page, client }) => {
    const projet = await client.exemple("Document visé");
    await client.action("ajouter_document", {
      projet,
      nom_fichier: "charte-interne.md",
      contenu_b64: Buffer.from("# Charte interne\n\nLe texte.\n").toString("base64"),
    });
    await ouvrirProjet(page, projet);
    await parLaPalette(page, "charte", /^charte/i);
    const vue = rubrique(page, "Connaissances");
    await expect(vue.getByRole("region", { name: /^Fiche de charte/i })).toBeVisible(VITE);
    await expect(vue.getByText(/n'existe plus/)).toHaveCount(0);
    // Refermer sa fiche ne le dit pas disparu.
    const documents = vue.getByRole("list", { name: "Documents du projet" });
    await documents.getByRole("button", { name: /^charte/i }).click();
    await expect(vue.getByRole("region", { name: /^Fiche de charte/i })).toHaveCount(0);
    await expect(vue.getByText(/n'est plus dans le projet/)).toHaveCount(0, VITE);
  });

  test("sans projet, la palette range les rubriques sous « Paramètres »", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("button", { name: "Paramètres" })).toBeVisible();
    await chercher(page, "apparence", /^Apparence/);
    const groupe = palette(page).getByRole("group", { name: "Paramètres", exact: true });
    await expect(groupe.getByRole("option", { name: /^Apparence/ })).toBeVisible(VITE);
  });

  test("le rail des Paramètres revient entier à la réouverture", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Paramètres" }).click();
    await fenetre(page).getByLabel("Rechercher une rubrique").fill("zzz");
    await expect(onglet(page, "Skills")).toHaveCount(0);
    await fermer(page);
    await page.getByRole("button", { name: "Paramètres" }).click();
    await expect(onglet(page, "Skills")).toBeVisible(VITE);
  });

  test("en plein écran, ⌘K n'ouvre pas une palette invisible", async ({ page, client }) => {
    const projet = await client.exemple("Plein écran");
    await client.demander(projet, "Fais un support");
    await ouvrirProjet(page, projet);
    await parLaPalette(page, "boutiques", /^Ventes des boutiques/);
    await expect(support(page).getByText("1 / 9")).toBeVisible();
    await page.keyboard.press("ControlOrMeta+Shift+f");
    const pleinEcran = () => page.evaluate(() => document.fullscreenElement !== null);
    await expect.poll(pleinEcran).toBe(true);
    await page.keyboard.press("ControlOrMeta+k");
    // Seul le contenu de l'élément en plein écran se voit : une boîte ailleurs est cachée.
    const cachees = await page.evaluate(() => {
      const devant = document.fullscreenElement;
      const boites = [...document.querySelectorAll('[role="dialog"]')];
      return boites.filter((boite) => devant !== null && !devant.contains(boite)).length;
    });
    expect(cachees).toBe(0);
  });
});

test("les étapes d'un tour fini suivent Apparence, puis la commande de la palette", async ({
  page,
  client,
}) => {
  const projet = await client.exemple("Étapes montrées");
  const vue = await ouvrirRubrique(page, projet, "apparence", "Apparence");
  await vue.getByRole("radio", { name: /^Tout montrer/ }).check();
  await fermer(page);
  await envoyer(page, "Fais un support", "Le support est publié");
  const etapes = messages(page).getByRole("button", { name: /^Requête : / });
  const resume = messages(page).getByText(/^\d requêtes/);
  await expect(etapes).toHaveCount(3);
  await expect(resume).toHaveCount(0);
  await parLaPalette(page, "résumer les étapes", /^Montrer ou résumer/);
  await expect(resume.first()).toBeVisible();
  await expect(etapes).not.toHaveCount(3);
  await page.getByRole("button", { name: "Paramètres" }).click();
  await expect(vue.getByRole("radio", { name: /^Résumer/ })).toBeChecked();
});
