// Essais du support : lecture, présentation, édition, versions, preuves, exports et rejeu.
import { cp, readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import type { Download, Locator, Page } from "@playwright/test";
import type { ClientBac } from "./bac/client.ts";
import type { Bac } from "./bac/pile.ts";
import { SCENARIOS } from "./bac/scenarios.ts";
import { test as base, envoyer, expect, messages, ouvrirProjet, saisie } from "./essai.ts";

const TITRE_LYON = "Lyon porte le chiffre d'affaires avec 362 730 €";
const TITRE_INVENTE = "Lyon atteint 999 111 € de chiffre d'affaires";
const TITRE_MOIS = "Le chiffre d'affaires culmine en novembre 2024";

interface Projet {
  id: string;
  /** Un support jamais modifié : « Ventes des boutiques », 9 diapositives, version 1. */
  support: string;
}

// Un projet par processus : le préparer coûte plus cher que la plupart des essais. Un essai qui
// écrit dans un support crée le sien (`supportNeuf`) ; celui qui touche aux sources, son projet.
const test = base.extend<object, { projet: Projet }>({
  projet: [
    async ({ client }, use) => {
      const id = await client.exemple("Essais du support");
      const tour = await client.demander(id, "Fais un support");
      await use({ id, support: tour.supports[0]!.support });
    },
    { scope: "worker", timeout: 60_000 },
  ],
});

interface Demande {
  titre: string;
  sections: { diapositives: { titre: string; commentaire?: string }[] }[];
}

/** Un support de plus dans le projet, au contenu de « Ventes des boutiques » sous un autre titre. */
async function supportNeuf(
  bac: Bac,
  client: ClientBac,
  projet: string,
  titre: string,
  retoucher: (demande: Demande) => void = () => undefined,
) {
  const modele = SCENARIOS.find((s) => s.quand === "un support")!;
  const etapes = structuredClone(modele.etapes);
  for (const outil of etapes.flatMap((e) => e.outils ?? [])) {
    if (outil.nom !== "composer_support") continue;
    const demande = outil.args as Demande;
    demande.titre = titre;
    retoucher(demande);
  }
  bac.modele.ajouter([{ quand: `support « ${titre} »`, etapes }]);
  const tour = await client.demander(projet, `Fais le support « ${titre} »`);
  return tour.supports[0]!.support;
}

const panneau = (page: Page) => page.getByRole("complementary", { name: "Support" });
const edition = (page: Page) => panneau(page).getByRole("region", { name: /^Édition en cours/ });
const rang = (page: Page) => panneau(page).locator("span[aria-live=polite].tabular-nums");
const boutonVersions = (page: Page) =>
  panneau(page).getByRole("button", { name: /^Version du support/ });

/** Ouvre un support par la barre du projet. */
async function ouvrirSupport(page: Page, projet: string, titre: string, diapositives = 9) {
  await ouvrirProjet(page, projet);
  const section = page.getByRole("button", { name: /^Supports \d/ });
  await expect(section).toBeVisible();
  if ((await section.getAttribute("aria-expanded")) !== "true") await section.click();
  await page
    .getByRole("list", { name: "Supports" })
    .getByRole("button", { name: new RegExp(`^${titre}`) })
    .click();
  await expect(panneau(page).getByRole("heading", { name: titre }).first()).toBeVisible();
  await expect(rang(page)).toHaveText(`1 / ${diapositives}`);
}

async function allerA(page: Page, numero: number) {
  await vignette(page, numero).click();
  await expect(rang(page)).toHaveText(new RegExp(`^${numero} /`));
}

/** Ouvre l'édition et attend son premier aperçu. */
async function modifier(page: Page) {
  await panneau(page).getByRole("button", { name: "Modifier", exact: true }).click();
  await expect(edition(page).getByText("Diapositive affichée")).toBeVisible();
}

/** Attend que l'aperçu porte `n` changements et que les gestes soient de nouveau permis. */
async function changements(page: Page, n: number) {
  const compte = n === 0 ? "aucun changement" : `${n} changement${n > 1 ? "s" : ""}`;
  await expect(
    edition(page).getByRole("heading", { name: `Édition en cours ${compte}` }),
  ).toBeVisible();
  await expect(edition(page).getByRole("button", { name: "Retour arrière" })).toBeEnabled({
    enabled: n > 0,
  });
}

/** Remplace un texte de la diapositive affichée, sans valider. */
async function ecrire(page: Page, avant: string, apres: string): Promise<Locator> {
  await panneau(page)
    .getByRole("button", { name: `Modifier : ${avant}` })
    .click();
  const champ = panneau(page).getByRole("textbox", { name: "Texte modifié" });
  await champ.fill(apres);
  return champ;
}

const contenuDe = async (fichier: Download) => readFile(await fichier.path(), "utf8");

const vignette = (page: Page, numero: number) =>
  panneau(page).getByRole("button", { name: `Diapositive ${numero}`, exact: true });

/** La fiche d'une version, lue sur le disque ; l'appel échoue si elle n'est pas publiée. */
const version = async (client: ClientBac, projet: string, support: string, numero: number) =>
  JSON.parse(
    await client.fichier(projet, "supports", support, `v${numero}`, "fiche.json"),
  ) as Record<string, unknown>;

/** Titres des diapositives d'une version, par section, tels que publiés. */
async function titres(client: ClientBac, projet: string, support: string, numero: number) {
  const rejeu = await client.fichier(projet, "supports", support, `v${numero}`, "rejeu.json");
  return (JSON.parse(rejeu) as { demande: Demande }).demande.sections.map((s) =>
    s.diapositives.map((d) => d.titre),
  );
}

/** Dépose de nouveau `ventes.csv`. */
const redeposer = (client: ClientBac, projet: string, lignes: string[]) =>
  client.action("ajouter_source", {
    projet,
    nom_fichier: "ventes.csv",
    contenu_b64: Buffer.from(lignes.join("\n")).toString("base64"),
  });

/** Les lignes d'une ville (toutes si vide) avec 100 € de chiffre d'affaires en plus. */
const plusCent = (csv: string[], ville: string) =>
  csv.map((ligne, i) => {
    const cases = ligne.split(",");
    if (i > 0 && cases[1]!.includes(ville)) cases[3] = String(Number(cases[3]) + 100);
    return cases.join(",");
  });

/** Un projet dont le support, automatisé (« Bilan »), se rejoue sans aucun texte à revoir. */
async function pretARejouer(bac: Bac, client: ClientBac, titre: string) {
  const id = await client.exemple(titre);
  // Aucun texte ne cite un chiffre : le rejeu publie sans rien demander.
  const support = await supportNeuf(bac, client, id, titre, (demande) => {
    demande.sections[0]!.diapositives[0]!.titre = "Lyon porte le chiffre d'affaires";
    demande.sections[0]!.diapositives[0]!.commentaire = "Nantes suit.";
    demande.sections[1]!.diapositives[0]!.commentaire = "Le magasin reste devant.";
  });
  await client.action("creer_automatisation", { projet: id, support, version: 1, titre: "Bilan" });
  const csv = (await client.fichier(id, "sources", "ventes.csv")).trim().split("\n");
  await redeposer(client, id, plusCent(csv, ""));
  return { id, support };
}

/** Retient les appels à l'agent qui portent `motif` ; la fonction rendue les laisse partir. */
async function retenir(page: Page, bac: Bac, motif: string): Promise<() => void> {
  let lacher = () => {};
  const lache = new Promise<void>((suite) => (lacher = suite));
  await page.route(`${bac.agent}/runs/wait`, async (route) => {
    if (route.request().postData()?.includes(motif)) await lache;
    await route.continue();
  });
  return () => lacher();
}

/** Un projet dont le support « Cinq textes », automatisé, a cinq textes à revoir au rejeu. */
async function cinqTextes(bac: Bac, client: ClientBac) {
  const id = await client.exemple("Cinq textes");
  const support = await supportNeuf(bac, client, id, "Cinq textes", (demande) => {
    demande.sections[0]!.diapositives[1]!.titre =
      "Le chiffre d'affaires culmine à 41 120 € en novembre 2024";
    demande.sections[1]!.diapositives[0]!.titre = "Le web vend pour 221 320 €";
  });
  await client.action("creer_automatisation", { projet: id, support, version: 1, titre: "Cinq" });
  const csv = (await client.fichier(id, "sources", "ventes.csv")).trim().split("\n");
  await redeposer(client, id, plusCent(csv, ""));
  return id;
}

test.describe("lire et présenter", () => {
  test("on parcourt les diapositives aux boutons, au clavier et par les vignettes", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    const support = panneau(page);
    await expect(support.getByRole("button", { name: "Diapositive précédente" })).toBeDisabled();
    await support.getByRole("button", { name: "Diapositive suivante" }).click();
    await expect(rang(page)).toHaveText("2 / 9");
    await page.keyboard.press("ArrowRight");
    await expect(rang(page)).toHaveText("3 / 9");
    await allerA(page, 5);
    await expect(support.getByRole("heading", { name: TITRE_LYON }).first()).toBeVisible();
    await page.keyboard.press("End");
    await expect(rang(page)).toHaveText("9 / 9");
    await page.keyboard.press("ArrowRight");
    await expect(rang(page)).toHaveText("9 / 9");
    await page.keyboard.press("Home");
    await expect(rang(page)).toHaveText("1 / 9");
  });

  test("les flèches répondent encore après avoir atteint la fin au bouton", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await allerA(page, 8);
    await panneau(page).getByRole("button", { name: "Diapositive suivante" }).click();
    await expect(rang(page)).toHaveText("9 / 9");
    // Le bouton se désactive sous le focus : le navigateur le rend à la page au rendu suivant.
    await page.evaluate(
      () => new Promise((suite) => requestAnimationFrame(() => setTimeout(suite, 50))),
    );
    await page.keyboard.press("ArrowLeft");
    await expect(rang(page)).toHaveText("8 / 9", { timeout: 1500 });
  });

  test("présenter ne montre que la diapositive, suit le clavier et rend la vue à sa place", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await allerA(page, 4);
    await panneau(page).getByRole("button", { name: "Présenter" }).click();
    const ecran = page.locator(":fullscreen");
    await expect(ecran).toHaveCount(1);
    await expect(ecran.getByRole("button")).toHaveCount(0);
    await page.keyboard.press(" ");
    await expect(ecran.getByRole("heading", { name: TITRE_LYON })).toBeVisible();
    await page.evaluate(() => document.exitFullscreen());
    await expect(ecran).toHaveCount(0);
    await expect(rang(page)).toHaveText("5 / 9");
  });

  test("le plein écran demandé depuis les Preuves ouvre le diaporama", async ({ page, projet }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await allerA(page, 4);
    await panneau(page).getByRole("tab", { name: "Preuves" }).click();
    await expect(rang(page)).toHaveCount(0);
    await page.keyboard.press("ControlOrMeta+Shift+f");
    await expect(page.locator(":fullscreen")).toHaveCount(1);
    await page.evaluate(() => document.exitFullscreen());
    await expect(rang(page)).toHaveText("4 / 9");
  });
});

test.describe("modifier", () => {
  test("texte, composition et ordre se publient en une seule version", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "Édition groupée");
    await ouvrirSupport(page, projet.id, "Édition groupée");
    await modifier(page);
    await allerA(page, 5);
    await (await ecrire(page, TITRE_LYON, TITRE_INVENTE)).press("Enter");
    await changements(page, 1);
    // Le chiffre saisi à la main est permis, et signalé avant de publier (décision 0006).
    await expect(edition(page).getByText("Diapositive 1 : titre : 999 111")).toBeVisible();
    await panneau(page).getByRole("button", { name: "Composition du graphique : Barres" }).click();
    await page.getByRole("menuitem", { name: "Tableau", exact: true }).click();
    await changements(page, 2);
    // Glisser la vignette sur l'intercalaire « Canaux » : en tête de la seconde section.
    // La vignette 5 à gauche de la pellicule : la 7 est alors visible aussi.
    await vignette(page, 5).evaluate((v) => v.scrollIntoView({ inline: "start" }));
    const [depart, arrivee] = [
      (await vignette(page, 5).boundingBox())!,
      (await vignette(page, 7).boundingBox())!,
    ];
    await page.mouse.move(depart.x + 60, depart.y + 40);
    await page.mouse.down();
    await page.mouse.move(depart.x + 90, depart.y + 45, { steps: 5 });
    await page.mouse.move(arrivee.x + 60, arrivee.y + 40, { steps: 15 });
    await page.mouse.up();
    await changements(page, 3);
    await expect(rang(page)).toHaveText("7 / 9");
    await expect(version(client, projet.id, support, 2)).rejects.toThrow();
    await edition(page).getByRole("button", { name: "Publier" }).click();
    await expect(boutonVersions(page)).toHaveText(/^v2 · édition/);

    expect(await titres(client, projet.id, support, 2)).toEqual([
      [TITRE_MOIS],
      [TITRE_INVENTE, "Le magasin vend plus que le web"],
    ]);
    expect((await titres(client, projet.id, support, 1))[0]).toEqual([TITRE_LYON, TITRE_MOIS]);
    expect((await version(client, projet.id, support, 2)).textes_non_verifies).toEqual([
      { chemin: "sections[1].diapositives[0].titre", nombres: ["999 111"] },
    ]);
    await expect(version(client, projet.id, support, 3)).rejects.toThrow();
    await expect(panneau(page).getByRole("cell", { name: "Nantes" }).first()).toBeVisible();
  });

  test("le badge et les réserves annoncent le même nombre de chiffres non vérifiés", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "Chiffre saisi");
    await client.action("publier_edition", {
      projet: projet.id,
      support,
      version: 1,
      changements: [
        { type: "texte", chemin: "sections[0].diapositives[0].titre", texte: TITRE_INVENTE },
      ],
    });
    await ouvrirSupport(page, projet.id, "Chiffre saisi");
    const reserve = panneau(page)
      .getByRole("listitem")
      .filter({ hasText: /^1 chiffre non vérifié$/ });
    await expect(reserve).toBeVisible();
    await expect(panneau(page).getByRole("button", { name: /ouvrir les preuves$/ })).toHaveText(
      "1 chiffre non vérifié",
      { timeout: 1500 },
    );
  });

  test("« Publier » cliqué pendant la saisie d'un texte publie ce texte", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    await supportNeuf(bac, client, projet.id, "Publication directe");
    await ouvrirSupport(page, projet.id, "Publication directe");
    await modifier(page);
    await allerA(page, 5);
    await (await ecrire(page, TITRE_LYON, "Lyon domine Nantes")).press("Enter");
    await changements(page, 1);
    await ecrire(page, "Nantes suit avec 246 150 €.", "Nantes suit de loin.");
    await edition(page).getByRole("button", { name: "Publier" }).click();
    await expect(boutonVersions(page)).toHaveText(/^v2 · édition/, { timeout: 5000 });
  });

  test("« Publier » sur un texte refusé n'écrit rien, puis publie le premier texte accepté", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "Refus puis publication");
    await ouvrirSupport(page, projet.id, "Refus puis publication");
    await modifier(page);
    await allerA(page, 5);
    const champ = await ecrire(page, TITRE_LYON, "");
    // Aucun changement encore : le bouton est inactif, `force` clique sans attendre le contraire.
    const publier = edition(page).getByRole("button", { name: "Publier" });
    await publier.click({ force: true });
    await expect(edition(page).getByRole("alert")).toContainText("ne peut pas être vide");
    await expect(champ).toHaveAttribute("aria-invalid", "true");
    await champ.fill("Lyon domine Nantes");
    await champ.press("Enter");
    // Le clic refusé est oublié : ce texte accepté ne part pas seul.
    await changements(page, 1);
    await expect(version(client, projet.id, support, 2)).rejects.toThrow();
    await edition(page).getByRole("button", { name: "Retour arrière" }).click();
    await changements(page, 0);
    await ecrire(page, TITRE_LYON, "Lyon devance Nantes");
    await publier.click({ force: true });
    await expect(boutonVersions(page)).toHaveText(/^v2 · édition/);
    expect((await titres(client, projet.id, support, 2))[0]![0]).toBe("Lyon devance Nantes");
  });

  test("au clavier, une commande de l'édition garde le focus après son geste", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await modifier(page);
    await allerA(page, 5);
    const menu = panneau(page).getByRole("button", { name: /^Composition du graphique/ });
    await menu.press("Enter");
    await page.getByRole("menuitem", { name: "Tableau", exact: true }).press("Enter");
    await changements(page, 1);
    await expect(menu).toBeFocused();
    const annexe = edition(page).getByRole("switch", { name: "En annexe" });
    await annexe.press(" ");
    await changements(page, 2);
    await expect(annexe).toBeFocused();
    const retour = edition(page).getByRole("button", { name: "Retour arrière" });
    await retour.press("Enter");
    await changements(page, 1);
    await retour.press("Enter");
    // Plus rien à défaire : la commande s'éteint sous le focus, qui reste.
    await changements(page, 0);
    await expect(retour).toBeFocused();
    await retour.press("Enter");
    await changements(page, 0);
  });

  test("Maj+Entrée va à la ligne, à l'écran comme dans l'export", async ({
    page,
    context,
    bac,
    client,
    projet,
  }) => {
    await supportNeuf(bac, client, projet.id, "Deux lignes");
    await ouvrirSupport(page, projet.id, "Deux lignes");
    await modifier(page);
    await allerA(page, 5);
    const champ = await ecrire(page, "Nantes suit avec 246 150 €.", "Nantes suit.");
    await champ.press("Shift+Enter");
    await champ.pressSequentially("Deuxième ligne.");
    await champ.press("Enter");
    await changements(page, 1);
    await edition(page).getByRole("button", { name: "Publier" }).click();
    await expect(boutonVersions(page)).toHaveText(/^v2 · édition/);
    const affiche = panneau(page).getByRole("tabpanel").getByTitle("Nantes suit.").first();
    await expect(affiche).toHaveJSProperty("innerText", "Nantes suit.\nDeuxième ligne.");

    await panneau(page).getByRole("button", { name: "Exporter", exact: true }).click();
    const fichier = page.waitForEvent("download");
    await page.getByRole("menuitem", { name: "Diaporama (HTML)" }).click();
    const export_ = await context.newPage();
    await export_.setContent(await contenuDe(await fichier));
    await expect(export_.getByTitle("Nantes suit.").first()).toHaveJSProperty(
      "innerText",
      "Nantes suit.\nDeuxième ligne.",
    );
  });

  test("un titre vide est refusé sans perdre la saisie, Échap l'abandonne", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await modifier(page);
    await allerA(page, 5);
    const champ = await ecrire(page, TITRE_LYON, "");
    await champ.press("Enter");
    await expect(edition(page).getByRole("alert")).toContainText("ne peut pas être vide");
    await expect(champ).toHaveAttribute("aria-invalid", "true");
    await champ.press("Escape");
    await expect(edition(page).getByRole("alert")).toHaveCount(0);
    await expect(
      panneau(page).getByRole("button", { name: `Modifier : ${TITRE_LYON}` }),
    ).toBeFocused();
    await changements(page, 0);
  });

  test("fermer avec un changement non publié demande confirmation et n'écrit rien", async ({
    page,
    client,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await modifier(page);
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    const boite = page.getByRole("alertdialog");
    await panneau(page).getByRole("button", { name: "Fermer le support" }).click();
    await expect(boite).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(boite).toHaveCount(0);
    await changements(page, 1);
    await panneau(page).getByRole("button", { name: "Fermer le support" }).click();
    await boite.getByRole("button", { name: "Quitter sans publier" }).click();
    await expect(panneau(page)).toHaveCount(0);
    await expect(version(client, projet.id, projet.support, 2)).rejects.toThrow();
  });

  test("un support composé par l'agent n'emporte pas l'édition en cours d'un autre", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await modifier(page);
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    await envoyer(page, "Fais un compte rendu", "Le compte rendu est publié.");
    // L'édition est restée, ou l'app demande avant de la perdre.
    await expect(edition(page).or(page.getByRole("alertdialog")).first()).toBeVisible({
      timeout: 1500,
    });
  });

  test("un support arrivé pendant une saisie s'annonce, et s'ouvre après confirmation", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await modifier(page);
    await allerA(page, 5);
    // Le texte est tapé, pas encore validé : aucun changement n'est enregistré.
    await saisie(page).fill("Fais un compte rendu");
    await saisie(page).press("Enter");
    const champ = await ecrire(page, TITRE_LYON, "Lyon domine Nantes");
    const annonce = panneau(page).getByRole("status").filter({ hasText: "Nouveau support" });
    await expect(annonce).toContainText("« Compte rendu des ventes »");
    await expect(champ).toHaveValue("Lyon domine Nantes");
    const boite = page.getByRole("alertdialog");
    await annonce.getByRole("button", { name: "Ouvrir" }).click();
    await boite.getByRole("button", { name: "Continuer la modification" }).click();
    await changements(page, 1);
    await annonce.getByRole("button", { name: "Ouvrir" }).click();
    await boite.getByRole("button", { name: "Quitter sans publier" }).click();
    await expect(
      panneau(page).getByRole("heading", { name: "Compte rendu des ventes" }).first(),
    ).toBeVisible();
    await expect(annonce).toHaveCount(0);
    await expect(edition(page)).toHaveCount(0);
  });

  test("« Ouvrir » dans le fil demande confirmation avant de quitter une édition", async ({
    page,
    projet,
  }) => {
    await ouvrirProjet(page, projet.id);
    await envoyer(page, "Fais un compte rendu", "Le compte rendu est publié.");
    await modifier(page);
    await panneau(page)
      .getByRole("button", { name: /^Modifier : / })
      .first()
      .click();
    const champ = panneau(page).getByRole("textbox", { name: "Texte modifié" });
    await champ.fill("Bilan des ventes");
    await champ.press("Enter");
    await changements(page, 1);
    await messages(page)
      .getByRole("button", { name: /1 support composé/ })
      .click();
    await messages(page).getByRole("button", { name: "Ouvrir", exact: true }).click();
    await page
      .getByRole("alertdialog")
      .getByRole("button", { name: "Continuer la modification" })
      .click();
    await changements(page, 1);
  });

  test("archiver le support en cours d'édition demande confirmation avant d'écrire", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "À archiver");
    const archive = async () =>
      (
        await client.lire<{ supports: { support: string; archive?: boolean }[] }>("ouvrir", {
          projet: projet.id,
        })
      ).supports.find((s) => s.support === support)?.archive === true;
    await ouvrirSupport(page, projet.id, "À archiver");
    await modifier(page);
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    const boite = page.getByRole("alertdialog");
    const archiver = async () => {
      await page.getByRole("button", { name: "Actions pour le support « À archiver »" }).click();
      await page.getByRole("menuitem", { name: "Archiver" }).click();
    };
    await archiver();
    await boite.getByRole("button", { name: "Continuer la modification" }).click();
    await changements(page, 1);
    expect(await archive()).toBe(false);
    await archiver();
    await boite.getByRole("button", { name: "Quitter sans publier" }).click();
    await expect(panneau(page)).toHaveCount(0);
    expect(await archive()).toBe(true);
  });

  test("une édition quittée sans publier ne revient pas avec son support", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    await supportNeuf(bac, client, projet.id, "Abandonnée");
    await ouvrirSupport(page, projet.id, "Abandonnée");
    await modifier(page);
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    const ligne = (titre: RegExp) =>
      page.getByRole("list", { name: "Supports" }).getByRole("button", { name: titre });
    await ligne(/^Ventes des boutiques/).click();
    await page
      .getByRole("alertdialog")
      .getByRole("button", { name: "Quitter sans publier" })
      .click();
    await expect(
      panneau(page).getByRole("heading", { name: "Ventes des boutiques" }).first(),
    ).toBeVisible();
    await ligne(/^Abandonnée/).click();
    await expect(panneau(page).getByRole("heading", { name: "Abandonnée" }).first()).toBeVisible();
    // Le bouton revient avec les textes de la version : l'édition, elle, ne revient pas.
    await expect(
      panneau(page).getByRole("button", { name: "Modifier", exact: true }),
    ).toHaveAttribute("aria-pressed", "false");
    await expect(edition(page)).toHaveCount(0);
  });

  for (const sortie of [
    { nom: "Fermer le support", role: "button" },
    { nom: "Preuves", role: "tab" },
  ] as const)
    test(`« Publier » retenu ne part plus une fois « ${sortie.nom} » demandé`, async ({
      page,
      bac,
      client,
      projet,
    }) => {
      const titre = `Publication retenue, ${sortie.role}`;
      const support = await supportNeuf(bac, client, projet.id, titre);
      await ouvrirSupport(page, projet.id, titre);
      await modifier(page);
      await allerA(page, 5);
      const accepter = await retenir(page, bac, "apercu_edition");
      await ecrire(page, TITRE_LYON, "Lyon domine Nantes");
      const publier = edition(page).getByRole("button", { name: "Publier" });
      await publier.click({ force: true });
      await panneau(page).getByRole(sortie.role, { name: sortie.nom }).click();
      await page
        .getByRole("alertdialog")
        .getByRole("button", { name: /^Continuer/ })
        .click();
      accepter();
      await changements(page, 1);
      await expect(publier).toBeEnabled();
      await expect(version(client, projet.id, support, 2)).rejects.toThrow();
    });

  test("un raccourci pendant la frappe d'un texte demande confirmation", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "Frappe et raccourci");
    await client.action("restaurer_version", { projet: projet.id, support, version: 1 });
    await ouvrirSupport(page, projet.id, "Frappe et raccourci");
    await modifier(page);
    await allerA(page, 5);
    // Preuves, nouvelle conversation, version précédente.
    for (const touches of ["ControlOrMeta+Shift+P", "ControlOrMeta+n", "ControlOrMeta+["]) {
      await ecrire(page, TITRE_LYON, "Lyon domine Nantes");
      await page.keyboard.press(touches);
      await page
        .getByRole("alertdialog")
        .getByRole("button", { name: /^Continuer/ })
        .click();
      await changements(page, 1);
      // Le champ s'est fermé sous la question : le focus reste dans le support.
      await expect(panneau(page).locator(":focus")).toHaveCount(1);
      await edition(page).getByRole("button", { name: "Retour arrière" }).click();
      await changements(page, 0);
    }
  });

  test("supprimer un support annoncé retire son annonce", async ({ page, client }) => {
    const id = await client.exemple("Annonce retirée");
    await client.demander(id, "Fais un support");
    await ouvrirSupport(page, id, "Ventes des boutiques");
    await modifier(page);
    await envoyer(page, "Fais un compte rendu", "Le compte rendu est publié.");
    const annonce = panneau(page).getByRole("status").filter({ hasText: "Nouveau support" });
    await expect(annonce).toBeVisible();
    const actions = page.getByRole("button", {
      name: "Actions pour le support « Compte rendu des ventes »",
    });
    await actions.click();
    await page.getByRole("menuitem", { name: "Supprimer" }).click();
    const boite = page.getByRole("alertdialog");
    await boite.getByRole("button", { name: "Supprimer" }).click();
    // Ouverte, la boîte masque le reste de la page aux repères par rôle.
    await expect(boite).toHaveCount(0);
    await expect(actions).toHaveCount(0);
    await expect(annonce).toHaveCount(0);
    await expect(edition(page)).toBeVisible();
  });

  test("créer un projet demande confirmation avant de perdre une édition", async ({
    page,
    client,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await modifier(page);
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    await page.getByRole("button", { name: "Projets", exact: true }).click();
    await page.getByRole("button", { name: "Nouveau projet" }).click();
    const nom = page.getByRole("textbox", { name: "Nom du projet" });
    await nom.fill("Créé en édition");
    const boite = page.getByRole("alertdialog");
    await nom.press("Enter");
    await boite.getByRole("button", { name: "Continuer la modification" }).click();
    await changements(page, 1);
    await expect(nom).toHaveValue("Créé en édition");
    await expect(nom).toBeFocused();
    const crees = async () =>
      (await client.lire<{ nom: string }[]>("lister")).filter((p) => p.nom === "Créé en édition");
    expect(await crees()).toEqual([]);
    await nom.press("Enter");
    await boite.getByRole("button", { name: "Quitter sans publier" }).click();
    const barre = page.getByRole("complementary", { name: "Projet" });
    await expect(barre.getByRole("heading", { name: "Créé en édition" })).toBeVisible();
    await expect(panneau(page)).toHaveCount(0);
    expect(await crees()).toHaveLength(1);
  });

  test("un exemple riche créé pendant une édition s'annonce sans l'emporter", async ({
    page,
    bac,
    projet,
  }) => {
    // La vraie création dure 20 s : l'exemple simple, retenu, la remplace.
    let finir = () => {};
    const fini = new Promise<void>((suite) => (finir = suite));
    await page.route(`${bac.agent}/runs/wait`, async (route) => {
      const corps = route.request().postData() ?? "";
      if (!corps.includes("creer_exemple_riche")) return route.continue();
      await fini;
      await route.continue({ postData: corps.replace("creer_exemple_riche", "creer_exemple") });
    });
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await page.keyboard.press("ControlOrMeta+k");
    await page.getByRole("dialog").getByRole("combobox").fill("exemple riche");
    await page.keyboard.press("Enter");
    await modifier(page);
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    finir();
    await expect(
      page.getByRole("status").filter({ hasText: /Exemple : ventes.* créé/ }),
    ).toBeVisible();
    await changements(page, 1);
  });

  test("un clic sur une barre la met en avant, un second l'enlève, le retour arrière défait", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await modifier(page);
    await allerA(page, 5);
    const avant = edition(page).getByRole("button", { name: /^Mise en avant du graphique/ });
    const nantes = panneau(page)
      .getByRole("tabpanel")
      .locator(".recharts-responsive-container .recharts-bar-rectangle")
      .nth(1);
    await expect(avant).toHaveText("Lyon");
    await nantes.click();
    await changements(page, 1);
    await expect(avant).toHaveText("Nantes");
    await nantes.click();
    await changements(page, 2);
    await expect(avant).toHaveText("Aucune");
    await edition(page).getByRole("button", { name: "Retour arrière" }).click();
    await changements(page, 1);
    await expect(avant).toHaveText("Nantes");
  });

  test("le panneau d'édition se place à côté du diaporama quand la place le permet", async ({
    page,
    projet,
  }) => {
    await page.setViewportSize({ width: 1800, height: 900 });
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await modifier(page);
    const vue = (await panneau(page).getByRole("tabpanel").boundingBox())!;
    expect(vue.width, "42 rem au moins, le seuil de la mise en page").toBeGreaterThan(672);
    expect((await edition(page).boundingBox())!.x).toBeGreaterThan(vue.x + vue.width / 2);
  });

  test("à 720, 900 et 1152 px de panneau, rien ne déborde de l'édition", async ({
    page,
    projet,
  }) => {
    await page.setViewportSize({ width: 1800, height: 900 });
    for (const largeur of [720, 900, 1152]) {
      await page.goto("/");
      await page.evaluate((largeurSupport) => {
        const cle = "constat:interface:v1";
        const etat = JSON.parse(localStorage.getItem(cle) ?? "{}") as object;
        localStorage.setItem(cle, JSON.stringify({ version: 1, ...etat, largeurSupport }));
      }, largeur);
      await ouvrirSupport(page, projet.id, "Ventes des boutiques");
      await modifier(page);
      await allerA(page, 5);
      const cadre = (await panneau(page).boundingBox())!;
      expect(cadre.width).toBe(largeur);
      const dehors = await panneau(page).evaluate((aside) => {
        const bord = aside.getBoundingClientRect();
        // Le contenu de la diapositive et la pellicule sont coupés exprès.
        return [...aside.querySelectorAll("button, h3, label, ol[aria-label=Pellicule]")]
          .filter((e) => !e.closest("li"))
          .filter((e) => {
            const boite = e.getBoundingClientRect();
            return boite.right > bord.right + 1 || boite.bottom > bord.bottom + 1;
          })
          .map((e) => e.textContent);
      });
      expect(dehors).toEqual([]);
      const vue = (await panneau(page).getByLabel("Pellicule").boundingBox())!;
      expect(vue.x + vue.width).toBeLessThanOrEqual((await edition(page).boundingBox())!.x);
    }
  });
});

test.describe("preuves, avis et exports", () => {
  test("les preuves donnent la requête et le tableau, et certifient une analyse", async ({
    page,
    context,
    client,
    projet,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    const copie = () => page.evaluate(() => navigator.clipboard.readText());
    const certifiees = async () =>
      (
        await client.lire<{ certifiees: { question?: string }[] }>("ouvrir", { projet: projet.id })
      ).certifiees.map((c) => c.question);
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await panneau(page)
      .getByRole("button", { name: "Chiffres vérifiés, 3 analyses : ouvrir les preuves" })
      .click();
    await expect(panneau(page).getByRole("tab", { name: "Preuves" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const mois = panneau(page)
      .getByRole("article")
      .filter({ has: page.getByRole("heading", { name: "ca-par-mois" }) });
    await mois.getByRole("button", { name: "Copier le SQL" }).click();
    await expect.poll(copie).toContain("GROUP BY date");
    await mois.getByRole("button", { name: "Tableau (24 lignes)" }).click();
    await expect(mois.getByRole("row")).toHaveCount(7);
    await mois.getByRole("button", { name: "Voir les 24 lignes" }).click();
    await expect(mois.getByRole("row")).toHaveCount(25);
    await mois.getByRole("button", { name: "Copier en CSV" }).click();
    await expect.poll(async () => (await copie()).trim().split("\n").length).toBe(25);

    await mois.getByRole("button", { name: "Certifier l'analyse ca-par-mois" }).click();
    await page.getByRole("dialog").getByRole("textbox").fill("Comment évoluent les ventes ?");
    await page.getByRole("dialog").getByRole("button", { name: "Certifier" }).click();
    await expect(mois.getByText("Certifiée", { exact: true })).toBeVisible();
    expect(await certifiees()).toEqual(["Comment évoluent les ventes ?"]);
    await mois.getByRole("button", { name: "Retirer la certification de ca-par-mois" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Supprimer" }).click();
    await expect(
      mois.getByRole("button", { name: "Certifier l'analyse ca-par-mois" }),
    ).toBeVisible();
    expect(await certifiees()).toEqual([]);
  });

  test("une remarque de la relecture ouvre l'édition sur sa diapositive", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await panneau(page).getByRole("tab", { name: "Preuves" }).click();
    const relecture = panneau(page).getByRole("region", { name: "Relecture" });
    await relecture.getByRole("button", { name: "Relire ce support" }).click();
    await expect(
      relecture.getByText("Le titre pourrait dire ce qu'il faut décider."),
    ).toBeVisible();
    await relecture.getByRole("button", { name: "Modifier le texte" }).click();
    await expect(edition(page).getByText("Diapositive affichée")).toBeVisible();
    await expect(rang(page)).toHaveText("5 / 9");
  });

  test("un avis négatif demande un motif et l'écrit dans le journal", async ({
    page,
    client,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await panneau(page)
      .getByRole("button", { name: /^Avis négatif/ })
      .click();
    const boite = page.getByRole("dialog");
    await boite.getByRole("button", { name: "Envoyer" }).click();
    await expect(boite.getByRole("alert")).toHaveText("Indique un motif pour cet avis.");
    await boite.getByRole("textbox").fill("Le titre de l'été est trop long.");
    await boite.getByRole("button", { name: "Envoyer" }).click();
    await expect(boite).toHaveCount(0);
    await expect(panneau(page).getByText("Avis enregistré")).toBeVisible();
    const journal = await client.fichier(projet.id, "journal.jsonl");
    expect(JSON.parse(journal.trim().split("\n").at(-1)!)).toMatchObject({
      type: "avis",
      details: { avis: "bas", support: projet.support, motif: "Le titre de l'été est trop long." },
    });
  });

  test("les exports suivent l'onglet affiché, la méthode ne porte aucune valeur", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    const exporter = async (choix: string) => {
      await panneau(page).getByRole("button", { name: "Exporter", exact: true }).click();
      const fichier = page.waitForEvent("download");
      await page.getByRole("menuitem", { name: choix }).click();
      return fichier;
    };
    const diaporama = await contenuDe(await exporter("Diaporama (HTML)"));
    expect(diaporama).toContain("@page{size:1280px 720px");
    expect(diaporama).toContain("Nantes suit avec 246 150 €.");
    expect(diaporama).not.toContain("<script");

    const methode = await exporter("Méthode (Markdown)");
    expect(methode.suggestedFilename()).toBe("ventes-des-boutiques-v1-methode.md");
    const texte = await contenuDe(methode);
    expect(texte).toContain("SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville");
    expect(texte).not.toMatch(/246\s?150/);

    await panneau(page).getByRole("tab", { name: "Compte rendu" }).click();
    await expect(panneau(page).getByRole("listitem", { name: "Page 1" })).toBeVisible();
    expect(await contenuDe(await exporter("Compte rendu (HTML)"))).toContain(
      "@page{size:A4 portrait",
    );
  });

  test("l'export PDF imprime toutes les diapositives, dans un cadre à part", async ({
    page,
    projet,
  }) => {
    // La boîte d'impression du navigateur n'existe pas ici : le cadre imprimé dit ce qu'il porte.
    await page.addInitScript(() => {
      window.print = () => {
        (window.top as unknown as { imprime: unknown }).imprime = {
          cadre: window !== window.top,
          titre: document.title,
          texte: document.body.innerText,
        };
      };
    });
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await panneau(page).getByRole("button", { name: "Exporter", exact: true }).click();
    await page.getByRole("menuitem", { name: "PDF" }).click();
    const imprime = () =>
      page.evaluate(
        () =>
          (window as unknown as { imprime?: { cadre: boolean; titre: string; texte: string } })
            .imprime,
      );
    await expect.poll(imprime).toMatchObject({ cadre: true, titre: "Ventes des boutiques" });
    const { texte } = (await imprime())!;
    for (let n = 2; n <= 9; n += 1) expect(texte).toContain(`${n} / 9`);
  });

  test("un compte rendu demandé s'ouvre en pages A4, aux couleurs de la marque", async ({
    page,
    client,
  }) => {
    const id = await client.exemple("Compte rendu de marque");
    const marque = {
      name: "Orvane",
      isDark: false,
      colors: { primary: "#B00020", text: "#1A1A1A", background: "#FFFFFF" },
    };
    await client.action("definir_marque", {
      projet: id,
      nom_fichier: "marque.json",
      contenu_b64: Buffer.from(JSON.stringify(marque)).toString("base64"),
    });
    await ouvrirProjet(page, id);
    await envoyer(page, "Fais un compte rendu en une page", "Le compte rendu est publié.");
    await expect(panneau(page).getByRole("tab", { name: "Compte rendu" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    const pages = panneau(page).getByRole("listitem", { name: /^Page \d/ });
    await expect(pages).toHaveCount(1);
    await expect(pages.locator(".recharts-bar-rectangle path").first()).toHaveCSS(
      "fill",
      "rgb(176, 0, 32)",
    );
    await panneau(page).getByRole("button", { name: "Toutes les pages" }).click();
    await expect(pages).toHaveCount(2);
  });
});

test.describe("versions", () => {
  test("on compare deux versions puis on restaure l'ancienne", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "Deux versions");
    await client.action("publier_edition", {
      projet: projet.id,
      support,
      version: 1,
      changements: [
        { type: "texte", chemin: "sections[1].diapositives[0].titre", texte: "Le web progresse" },
      ],
    });
    await ouvrirSupport(page, projet.id, "Deux versions");
    await boutonVersions(page).click();
    await page.getByRole("menuitem", { name: /^Comparer à v1/ }).click();
    const difference = panneau(page).getByRole("button", { name: /^Modifié/ });
    await expect(difference).toContainText(
      "« Le magasin vend plus que le web » → « Le web progresse »",
    );
    await difference.click();
    await expect(rang(page)).toHaveText(["8 / 9", "8 / 9"]);
    await panneau(page).getByRole("button", { name: "Quitter la comparaison" }).click();

    await boutonVersions(page).click();
    await page.getByRole("menuitem", { name: /^v1/ }).click();
    await expect(boutonVersions(page)).toHaveText(/^v1/);
    await boutonVersions(page).click();
    await page.getByRole("menuitem", { name: "Restaurer cette version (v1)" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Restaurer" }).click();
    await expect(boutonVersions(page)).toHaveText(/^v3 · restauration/);
    expect((await titres(client, projet.id, support, 3))[1]).toEqual([
      "Le magasin vend plus que le web",
    ]);
    expect((await titres(client, projet.id, support, 2))[1]).toEqual(["Le web progresse"]);
  });

  test("le menu d'un support aux nombreuses versions tient dans la fenêtre", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "Quatorze versions");
    // Treize copies de la première version : les publier prendrait une seconde chacune.
    const dossier = path.join(bac.dossier, "donnees", "projets", projet.id, "supports", support);
    for (let n = 2; n <= 14; n += 1) {
      await cp(path.join(dossier, "v1"), path.join(dossier, `v${n}`), { recursive: true });
      const fiche = await version(client, projet.id, support, n);
      await writeFile(
        path.join(dossier, `v${n}`, "fiche.json"),
        JSON.stringify({ ...fiche, version: n }),
      );
    }
    await ouvrirSupport(page, projet.id, "Quatorze versions");
    await boutonVersions(page).click();
    await expect(page.getByRole("menuitem")).toHaveCount(27);
    const menu = (await page.getByRole("menu").boundingBox())!;
    expect(menu.y + menu.height).toBeLessThanOrEqual(900);
  });
});

test.describe("rejouer", () => {
  test("une automatisation rejoue le support sur la source redéposée", async ({ page, client }) => {
    const id = await client.exemple("Rejeu");
    const { support } = (await client.demander(id, "Fais un support")).supports[0]!;
    await ouvrirSupport(page, id, "Ventes des boutiques");
    await panneau(page).getByRole("button", { name: "Automatiser" }).click();
    const boite = page.getByRole("dialog");
    await boite.getByRole("textbox", { name: "Titre de l'automatisation" }).fill("Bilan de l'été");
    await boite.getByRole("button", { name: "Créer" }).click();
    await expect(boite.getByText("Automatisation créée.")).toBeVisible();
    await boite.getByRole("button", { name: "Voir les automatisations" }).click();
    await expect(page.getByRole("dialog").getByText("Dernière exécution : jamais")).toBeVisible();

    // Une colonne manque : rien n'est publié.
    const csv = (await client.fichier(id, "sources", "ventes.csv")).trim().split("\n");
    await redeposer(
      client,
      id,
      csv.map((l) => l.split(",").slice(0, 4).join(",")),
    );
    await ouvrirSupport(page, id, "Ventes des boutiques");
    const rapport = panneau(page).getByRole("region", { name: "Compte rendu du rejeu" });
    const rejouer = panneau(page).getByRole("button", { name: "Rejouer", exact: true });
    await rejouer.click();
    await expect(rapport.getByRole("alert")).toContainText("marge");
    await expect(version(client, id, support, 2)).rejects.toThrow();

    // Même forme, Lyon vend 100 € de plus par ligne : les deux textes chiffrés sont à revoir.
    await redeposer(client, id, plusCent(csv, "Lyon"));
    await rejouer.click();
    const propositions = rapport.getByRole("button", { name: /^Reprendre la proposition/ });
    await expect(propositions).toHaveCount(2);
    await propositions.first().click();
    await propositions.last().click();
    await rapport.getByRole("button", { name: "Rejouer avec ces textes" }).click();
    await expect(boutonVersions(page)).toHaveText(/^v2 · rejeu/);
    await expect(rapport).toHaveCount(0);
    await allerA(page, 5);
    await expect(
      panneau(page)
        .getByRole("heading", { name: "Lyon porte le chiffre d'affaires avec 367 530 €" })
        .first(),
    ).toBeVisible();
    await expect(rejouer).toHaveCount(0);
  });

  test("« Rejouer avec ces textes » reste atteignable avec cinq textes à revoir", async ({
    page,
    bac,
    client,
  }) => {
    const id = await cinqTextes(bac, client);
    await ouvrirSupport(page, id, "Cinq textes");
    await panneau(page).getByRole("button", { name: "Rejouer", exact: true }).click();
    const rapport = panneau(page).getByRole("region", { name: "Compte rendu du rejeu" });
    await expect(rapport.getByRole("textbox")).toHaveCount(5);
    // À la molette, comme l'utilisateur : `click` ferait défiler un cadre qui ne défile pas.
    const cadre = (await rapport.boundingBox())!;
    await page.mouse.move(cadre.x + cadre.width / 2, cadre.y + 100);
    await page.mouse.wheel(0, 3000);
    await expect(rapport.getByRole("button", { name: "Rejouer avec ces textes" })).toBeInViewport({
      timeout: 1500,
    });
  });

  test("à 640 px de haut, les textes à revoir laissent voir la diapositive et l'action", async ({
    page,
    bac,
    client,
  }) => {
    const id = await cinqTextes(bac, client);
    await page.setViewportSize({ width: 1440, height: 640 });
    await ouvrirSupport(page, id, "Cinq textes");
    await panneau(page).getByRole("button", { name: "Rejouer", exact: true }).click();
    const rapport = panneau(page).getByRole("region", { name: "Compte rendu du rejeu" });
    await expect(rapport.getByRole("textbox")).toHaveCount(5);
    // Sans défiler : l'action est en pied, et le dernier texte s'atteint au clavier.
    const action = rapport.getByRole("button", { name: "Rejouer avec ces textes" });
    await expect(action).toBeInViewport({ ratio: 1 });
    const dernier = rapport.getByRole("textbox").last();
    await dernier.focus();
    await expect(dernier).toBeInViewport({ ratio: 1 });
    const pied = (await action.boundingBox())!;
    const champ = (await dernier.boundingBox())!;
    expect(champ.y + champ.height, "le pied ne couvre pas le champ").toBeLessThanOrEqual(pied.y);
    const diapositive = panneau(page).getByRole("tabpanel").locator(".shadow-level-3").first();
    expect((await diapositive.boundingBox())!.height).toBeGreaterThan(120);
  });

  test("rejouer depuis la source demande confirmation avant de perdre une édition", async ({
    page,
    bac,
    client,
  }) => {
    const { id, support } = await pretARejouer(bac, client, "Rejeu en édition");
    await ouvrirSupport(page, id, "Rejeu en édition");
    await modifier(page);
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    const boite = page.getByRole("alertdialog");
    const rejouer = page.getByRole("button", { name: "Rejouer Bilan" });
    await rejouer.click();
    await boite.getByRole("button", { name: "Continuer la modification" }).click();
    await changements(page, 1);
    await expect(version(client, id, support, 2)).rejects.toThrow();
    await rejouer.click();
    await boite.getByRole("button", { name: "Quitter sans publier" }).click();
    await expect(boutonVersions(page)).toHaveText(/^v2 · rejeu/);
    await expect(edition(page)).toHaveCount(0);
  });

  for (const { depuis, bouton } of [
    {
      depuis: "la source",
      bouton: (page: Page) => page.getByRole("button", { name: "Rejouer Bilan" }),
    },
    {
      depuis: "le support",
      bouton: (page: Page) => panneau(page).getByRole("button", { name: "Rejouer", exact: true }),
    },
  ])
    test(`un rejeu lancé depuis ${depuis} s'annonce sans emporter l'édition ouverte depuis`, async ({
      page,
      bac,
      client,
    }) => {
      const { id } = await pretARejouer(bac, client, `Rejeu tardif, ${depuis}`);
      await ouvrirSupport(page, id, `Rejeu tardif, ${depuis}`);
      const finir = await retenir(page, bac, '"rejouer"');
      await bouton(page).click();
      await modifier(page);
      await allerA(page, 5);
      await edition(page).getByRole("switch", { name: "En annexe" }).click();
      await changements(page, 1);
      finir();
      const annonce = panneau(page).getByRole("status").filter({ hasText: "Nouveau support" });
      await expect(annonce).toContainText("version 2");
      await changements(page, 1);
      await annonce.getByRole("button", { name: "Ouvrir" }).click();
      await page
        .getByRole("alertdialog")
        .getByRole("button", { name: "Quitter sans publier" })
        .click();
      await expect(boutonVersions(page)).toHaveText(/^v2 · rejeu/);
      await expect(edition(page)).toHaveCount(0);
      await expect(annonce).toHaveCount(0);
    });

  test("une restauration s'annonce sans emporter l'édition ouverte depuis", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "Restauration tardive");
    await client.action("restaurer_version", { projet: projet.id, support, version: 1 });
    await ouvrirSupport(page, projet.id, "Restauration tardive");
    await boutonVersions(page).click();
    await page.getByRole("menuitem", { name: /^v1/ }).click();
    await expect(boutonVersions(page)).toHaveText(/^v1/);
    const finir = await retenir(page, bac, '"restaurer_version"');
    await boutonVersions(page).click();
    await page.getByRole("menuitem", { name: "Restaurer cette version (v1)" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Restaurer" }).click();
    await modifier(page);
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    finir();
    const annonce = panneau(page).getByRole("status").filter({ hasText: "Nouveau support" });
    await expect(annonce).toContainText("version 3");
    await changements(page, 1);
  });

  for (const { depuis, bouton } of [
    {
      depuis: "la source",
      bouton: (page: Page) => page.getByRole("button", { name: "Rejouer Bilan" }),
    },
    {
      depuis: "le support",
      bouton: (page: Page) => panneau(page).getByRole("button", { name: "Rejouer", exact: true }),
    },
  ])
    test(`un rejeu lancé depuis ${depuis} et fini dans un autre projet s'annonce, sans s'y ouvrir`, async ({
      page,
      bac,
      client,
    }) => {
      const { id } = await pretARejouer(bac, client, `Rejeu quitté, ${depuis}`);
      const autre = await client.exemple(`Projet d'arrivée, ${depuis}`);
      await ouvrirSupport(page, id, `Rejeu quitté, ${depuis}`);
      const finir = await retenir(page, bac, '"rejouer"');
      await bouton(page).click();
      await page.getByRole("button", { name: "Projets", exact: true }).click();
      await page.locator(`[data-ligne="${autre}"]`).click();
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(
        `Projet d'arrivée, ${depuis}`,
      );
      finir();
      const annonce = page.getByRole("status").filter({ hasText: "version 2" });
      await expect(annonce).toContainText(`« Rejeu quitté, ${depuis} »`);
      await expect(panneau(page)).toHaveCount(0);
      await expect(page.getByText("Rejeu terminé")).toHaveCount(0);

      await annonce.getByRole("button", { name: "Fermer" }).click();
      await expect(annonce).toHaveCount(0);
    });

  test("Entrée dans le titre crée l'automatisation", async ({ page, bac, client, projet }) => {
    const support = await supportNeuf(bac, client, projet.id, "Entrée valide");
    await ouvrirSupport(page, projet.id, "Entrée valide");
    await panneau(page).getByRole("button", { name: "Automatiser" }).click();
    const boite = page.getByRole("dialog");
    const titre = boite.getByRole("textbox", { name: "Titre de l'automatisation" });
    await titre.fill("Bilan au clavier");
    await titre.press("Enter");
    await expect(boite.getByText("Automatisation créée.")).toBeVisible();
    const { automatisations } = await client.lire<{
      automatisations: { titre: string; support: string }[];
    }>("ouvrir", { projet: projet.id });
    expect(automatisations.filter((a) => a.support === support).map((a) => a.titre)).toEqual([
      "Bilan au clavier",
    ]);
  });
});

test.describe("panneau et liste", () => {
  test("la largeur choisie revient après un rechargement ; étroit, les actions passent dans un menu", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    const separateur = page.getByRole("separator", { name: "Redimensionner le support" });
    await expect(separateur).toHaveAttribute("aria-valuenow", "720");
    const prise = (await separateur.boundingBox())!;
    await page.mouse.move(prise.x + prise.width / 2, 450);
    await page.mouse.down();
    await page.mouse.move(1440 - 520, 450, { steps: 4 });
    await page.mouse.up();
    await expect(separateur).toHaveAttribute("aria-valuenow", "520");
    await separateur.press("ArrowRight");
    await expect(separateur).toHaveAttribute("aria-valuenow", "488");
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    await expect(separateur).toHaveAttribute("aria-valuenow", "488");
    await expect(panneau(page).getByRole("button", { name: "Exporter" })).toHaveCount(0);
    await panneau(page).getByRole("button", { name: "Plus d'actions" }).click();
    await page.getByRole("menuitem", { name: "Modifier" }).click();
    await expect(edition(page).getByText("Diapositive affichée")).toBeVisible();
  });

  test("une boîte ouverte depuis le menu « … » prend le focus, puis le rend au menu", async ({
    page,
    projet,
  }) => {
    await ouvrirSupport(page, projet.id, "Ventes des boutiques");
    const separateur = page.getByRole("separator", { name: "Redimensionner le support" });
    for (let i = 0; i < 7; i++) await separateur.press("ArrowRight");
    const menu = panneau(page).getByRole("button", { name: "Plus d'actions" });
    const choisir = async (action: string) => {
      await menu.press("Enter");
      await page.getByRole("menuitem", { name: action }).press("Enter");
      // Le menu parti pour de bon : il était l'élément auquel la boîte rendait le focus.
      await expect(page.locator("[role=menu]")).toHaveCount(0);
    };
    await choisir("Automatiser");
    const titre = page.getByRole("dialog").getByRole("textbox");
    await expect(titre).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(titre).toHaveCount(0);
    await expect(menu).toBeFocused();

    await choisir("Modifier");
    await allerA(page, 5);
    await edition(page).getByRole("switch", { name: "En annexe" }).click();
    await changements(page, 1);
    await choisir("Quitter l'édition");
    const boite = page.getByRole("alertdialog");
    await expect(boite.getByRole("button", { name: "Continuer l'édition" })).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(boite).toHaveCount(0);
    await expect(menu).toBeFocused();
  });

  test("le fil rouvre chaque version, et ses suites agissent sur le support", async ({
    page,
    client,
    projet,
  }) => {
    const premier = await client.demander(projet.id, "Fais un compte rendu");
    const second = await client.demander(projet.id, "Fais un compte rendu", premier.fil);
    const [v1, v2] = second.supports.map((s) => new RegExp(`^v${s.version} `));
    await ouvrirProjet(page, projet.id);
    await page
      .getByRole("list", { name: "Conversations" })
      .getByRole("button", { name: /^(?!Actions)/ })
      .first()
      .click();
    await expect(boutonVersions(page)).toHaveText(v2!);
    const fils = messages(page);
    await fils
      .getByRole("button", { name: /1 support composé/ })
      .first()
      .click();
    await fils.getByRole("button", { name: "Ouvrir", exact: true }).first().click();
    await expect(boutonVersions(page)).toHaveText(v1!);
    await page.getByRole("button", { name: "Voir les preuves" }).click();
    await expect(boutonVersions(page)).toHaveText(v2!);
    await expect(panneau(page).getByRole("tab", { name: "Preuves" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await page.getByRole("button", { name: "Modifier les textes" }).click();
    await expect(edition(page).getByText("Diapositive affichée")).toBeVisible();
  });

  test("un support renommé prend son nouveau titre dans le panneau ouvert", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    await supportNeuf(bac, client, projet.id, "Ancien titre");
    await ouvrirSupport(page, projet.id, "Ancien titre");
    await page.getByRole("button", { name: "Actions pour le support « Ancien titre »" }).click();
    await page.getByRole("menuitem", { name: "Renommer" }).click();
    const champ = page.getByRole("textbox", { name: "Nouveau titre du support" });
    await champ.fill("Bilan de l'été");
    await champ.press("Enter");
    await expect(
      page.getByRole("list", { name: "Supports" }).getByRole("button", { name: /^Bilan de l'été/ }),
    ).toBeVisible();
    await expect(panneau(page).getByRole("heading", { level: 2 }).first()).toHaveText(
      "Bilan de l'été",
      { timeout: 1500 },
    );
  });

  test("archiver puis supprimer le support affiché ferme son panneau", async ({
    page,
    bac,
    client,
    projet,
  }) => {
    const support = await supportNeuf(bac, client, projet.id, "À jeter");
    await ouvrirSupport(page, projet.id, "À jeter");
    const actions = page.getByRole("button", { name: "Actions pour le support « À jeter »" });
    await actions.click();
    await page.getByRole("menuitem", { name: "Archiver" }).click();
    await expect(panneau(page)).toHaveCount(0);
    await page.getByRole("button", { name: "Annuler", exact: true }).click();
    await page
      .getByRole("list", { name: "Supports" })
      .getByRole("button", { name: /^À jeter/ })
      .click();
    await expect(rang(page)).toHaveText("1 / 9");
    await actions.click();
    await page.getByRole("menuitem", { name: "Supprimer" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Supprimer" }).click();
    await expect(panneau(page)).toHaveCount(0);
    await expect(actions).toHaveCount(0);
    await expect(version(client, projet.id, support, 1)).rejects.toThrow();
    const corbeille = await readdir(path.join(bac.dossier, "donnees", "corbeille"), {
      recursive: true,
    });
    expect(corbeille.some((nom) => nom.includes(support))).toBe(true);
  });
});

test("un support publié garde masquées les valeurs sensibles qui ont quitté sa source", async ({
  page,
  client,
}) => {
  const id = await client.exemple("Colonne sensible et redépôt");
  await ouvrirProjet(page, id);
  await envoyer(page, "Calcule les ventes par ville", "Lyon vend pour");
  await client.demander(id, "Fais un support");

  const { contrats } = await client.lire<{
    contrats: Record<string, { contrat: { colonnes: { nom: string; sensible?: boolean }[] } }>;
  }>("ouvrir", { projet: id });
  const contrat = contrats["ventes"]!.contrat;
  for (const colonne of contrat.colonnes) colonne.sensible = colonne.nom === "ville";
  await client.action("definir_contrat", { projet: id, table: "ventes", contrat });
  // Le fichier suivant : Lyon n'y est plus, Nantes y reste.
  const csv = (await client.fichier(id, "sources", "ventes.csv")).trim();
  await redeposer(client, id, csv.replaceAll("Lyon", "Brest").split("\n"));

  await ouvrirSupport(page, id, "Ventes des boutiques");
  await allerA(page, 5);
  await expect(
    panneau(page).getByRole("heading", { name: "••• porte le chiffre d'affaires avec 362 730 €" }),
  ).not.toHaveCount(0);
  await expect(panneau(page).getByText("362 730").first()).toBeVisible();
  await expect(panneau(page)).not.toContainText("Lyon");
  await panneau(page).getByRole("tab", { name: "Preuves" }).click();
  await expect(panneau(page).getByText("Chiffre d'affaires par ville").first()).toBeVisible();
  await expect(panneau(page)).not.toContainText("Lyon");

  await page.getByRole("button", { name: "Voir le résultat" }).first().click();
  const resultat = messages(page).getByRole("table").first();
  await expect(resultat).toContainText("•••");
  await expect(resultat).not.toContainText(/Lyon|Nantes/);
});

test("le SQL des preuves et le contexte du modèle ne citent pas la ville qu'une requête écarte", async ({
  page,
  bac,
  client,
}) => {
  const requete = {
    id: "ca-hors-lyon",
    sql: "SELECT date, sum(ca) AS ca FROM ventes WHERE ville <> 'Lyon' AND canal = 'web' GROUP BY date ORDER BY date",
    description: "Chiffre d'affaires web par mois, hors Lyon",
  };
  const demande = {
    titre: "Ventes hors siège",
    sections: [
      {
        titre: "Saison",
        diapositives: [{ analyse: requete.id, titre: "Le web suit les saisons" }],
      },
    ],
    conclusion: ["Suivre le web."],
  };
  bac.modele.ajouter([
    {
      quand: "support hors siège",
      etapes: [
        { outils: [{ nom: "interroger", args: requete }] },
        { outils: [{ nom: "composer_support", args: demande }] },
        { texte: "Le support hors siège est publié." },
      ],
    },
  ]);
  const id = await client.exemple("Filtre sensible");
  await client.demander(id, "Fais le support hors siège");
  const { contrats } = await client.lire<{
    contrats: Record<string, { contrat: { colonnes: { nom: string; sensible?: boolean }[] } }>;
  }>("ouvrir", { projet: id });
  const contrat = contrats["ventes"]!.contrat;
  for (const colonne of contrat.colonnes) colonne.sensible = colonne.nom === "ville";
  await client.action("definir_contrat", { projet: id, table: "ventes", contrat });

  await ouvrirProjet(page, id);
  await envoyer(page, "Bonjour", "Que veux-tu regarder");
  const recu = JSON.stringify(bac.modele.requetes().at(-1)!.messages);
  expect(recu).toContain("Chiffre d'affaires web par mois, hors •••");
  expect(recu).not.toContain("Lyon");

  await ouvrirSupport(page, id, "Ventes hors siège", 3);
  await panneau(page).getByRole("tab", { name: "Preuves" }).click();
  await panneau(page).getByRole("button", { name: "Requête SQL" }).first().click();
  await expect(panneau(page)).toContainText("ville <> '•••'");
  await expect(panneau(page)).toContainText("canal = 'web'");
  await expect(panneau(page)).not.toContainText("Lyon");
});
