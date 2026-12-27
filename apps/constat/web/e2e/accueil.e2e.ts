// Essais de l'accueil, de la barre à deux niveaux et de ses lignes (projets, conversations, supports,
// sources), du dépôt de fichiers et des sources liées à un fichier du poste.
import { existsSync } from "node:fs";
import { readdir, rename, writeFile } from "node:fs/promises";
import path from "node:path";
import type { Locator, Page } from "@playwright/test";
import type { ClientBac } from "./bac/client.ts";
import type { Bac } from "./bac/pile.ts";
import { deposer, envoyer, expect, ouvrirProjet, saisie, test, toutLAgent } from "./essai.ts";

// --- Repères ----------------------------------------------------------------------------------

const barre = (page: Page) => page.getByRole("complementary", { name: "Projet" });
const liste = (page: Page, nom: string) =>
  barre(page).getByRole("list", { name: nom, exact: true });
const lignes = (page: Page, nom: string) => liste(page, nom).locator("li[data-id]");
/** Le bouton d'une ligne, par son identifiant (projet, fil, support ou table). */
const ligne = (page: Page, id: string) => barre(page).locator(`[data-ligne="${id}"]`);
const boite = (page: Page) => page.getByRole("alertdialog");
const compteRendu = (page: Page) =>
  barre(page).getByRole("list", { name: "Compte rendu du dépôt" });
const ajouterSource = (page: Page) =>
  barre(page).getByRole("button", { name: "Ajouter une source" });

/** Identifiants des lignes d'un groupe, dans l'ordre affiché. */
const ordre = (groupe: Locator) =>
  groupe.evaluateAll((elements) => elements.map((e) => e.getAttribute("data-id")));

async function ouvrirAccueil(page: Page) {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Essayer avec un exemple" })).toBeEnabled();
}

async function versLesProjets(page: Page) {
  await barre(page).getByRole("button", { name: "Projets", exact: true }).click();
  await expect(barre(page).getByRole("heading", { name: "Projets", exact: true })).toBeVisible();
}

/** Choisit une action dans le menu d'une ligne, ouvert par clic droit. */
async function menu(page: Page, id: string, action: string) {
  await ligne(page, id).click({ button: "right" });
  await page.getByRole("menuitem", { name: action }).click();
}

const creer = async (client: ClientBac, nom: string) =>
  (await client.action<{ id: string }>("creer", { nom })).id;

interface Fiche {
  id: string;
  nom: string;
  epingle?: boolean;
  archive?: boolean;
}
const projets = (client: ClientBac) => client.lire<Fiche[]>("lister", { inclure_archives: true });
const fiche = async (client: ClientBac, id: string) =>
  (await projets(client)).find((p) => p.id === id);

/** Un fil sans message, posé directement sur le serveur ; rend son identifiant. */
async function fil(bac: Bac, projet: string, titre: string, reste: object = {}): Promise<string> {
  const reponse = await fetch(`${bac.agent}/threads`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ metadata: { projet, titre, ...reste } }),
  });
  return ((await reponse.json()) as { thread_id: string }).thread_id;
}
const lireFil = (bac: Bac, id: string) => fetch(`${bac.agent}/threads/${id}`);
const metadonnees = async (bac: Bac, id: string) =>
  ((await (await lireFil(bac, id)).json()) as { metadata: Record<string, unknown> }).metadata;

const corbeille = async (bac: Bac) => {
  const dossier = path.join(bac.dossier, "donnees", "corbeille");
  return existsSync(dossier) ? readdir(dossier) : [];
};

const csv = (name: string, texte: string) => ({
  name,
  mimeType: "text/csv",
  buffer: Buffer.from(texte, "utf8"),
});

// --- Accueil ----------------------------------------------------------------------------------

test.describe("accueil", () => {
  test("les projets et « Commencer » passent avant l'état du poste, sauf erreur", async ({
    page,
    client,
  }) => {
    await creer(client, "Projet d'accueil");
    const titres = page.getByRole("main").getByRole("heading", { level: 2 });
    await ouvrirAccueil(page);
    await expect(titres).toHaveText(["Tes projets", "Commencer", "Nouveau projet", "Ton poste"]);

    await page.route("**/constat/projet/lecture", async (route) => {
      const corps = route.request().postDataJSON() as { action?: string };
      if (corps.action !== "diagnostiquer") return route.fallback();
      const reponse = await route.fetch();
      const texte = await reponse.text();
      await route.fulfill({
        response: reponse,
        body: texte.replace(/"etat": ?"ok"/, '"etat":"erreur"'),
      });
    });
    await page.reload();
    await expect(titres).toHaveText(["Ton poste", "Tes projets", "Commencer", "Nouveau projet"]);
  });

  test("le diagnostic copié donne l'état du poste, sans chemin du disque", async ({
    page,
    bac,
    context,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await ouvrirAccueil(page);
    await page.getByRole("button", { name: "Copier le diagnostic" }).click();
    await expect(page.getByText("Copié", { exact: true })).toBeVisible();

    const copie = await page.evaluate(() => navigator.clipboard.readText());
    expect(copie).toMatch(/^constat \d/);
    expect(copie).toContain("DuckDB : ok");
    expect(copie).not.toContain(path.basename(bac.dossier));
  });

  test("le diagnostic reconnaît une connexion locale qui répond", async ({ page, client }) => {
    // Le modèle par défaut du bac répond : c'est la preuve que la connexion marche.
    const projet = await client.exemple("Connexion locale");
    const tour = await client.demander(projet, "bonjour");
    expect(tour.etapes.at(-1)?.texte).toContain("Bonjour");

    await ouvrirAccueil(page);
    await expect(page.getByText("Le reste va bien")).toBeVisible();
    await expect(page.getByText("inconnu du diagnostic")).toHaveCount(0, { timeout: 500 });
  });

  test("une clé que LangSmith refuse se voit sur l'accueil, avec quoi faire", async ({
    page,
    bac,
  }) => {
    const cle = `${bac.agent}/constat/cles/LANGSMITH_API_KEY`;
    const corps = JSON.stringify({ valeur: "cle-refusee-abcd1234" });
    await fetch(cle, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: corps,
    });
    await fetch(`${bac.agent}/constat/langsmith/essai`, { method: "POST" });

    await ouvrirAccueil(page);
    const traces = page.getByRole("main").getByRole("listitem").filter({ hasText: "Traces" });
    await expect(traces).toContainText("LangSmith refuse la clé : aucune trace n'arrive.");
    await expect(traces).toContainText("Vérifie la région du compte dans Paramètres, Services");
    await fetch(cle, { method: "DELETE" });
  });

  test("un fichier lâché crée son projet, un fichier vide n'en crée pas", async ({
    page,
    client,
  }) => {
    await ouvrirAccueil(page);
    await deposer(page, [{ nom: "Dépôt creux.csv", contenu: "" }]);
    await expect(page.getByText("Le fichier est vide.")).toBeVisible();
    expect((await projets(client)).filter((p) => p.nom === "Dépôt creux")).toEqual([]);

    await deposer(page, [{ nom: "Été à la mer.csv", contenu: "plage,ca\nRoyan,12\nBatz,8\n" }]);
    await expect(ligne(page, "ete_a_la_mer")).toContainText("2 lignes, 2 colonnes");
    const cree = (await projets(client)).find((p) => p.nom === "Été à la mer");
    expect(await client.fichier(cree!.id, "sources", "ete_a_la_mer.csv")).toContain("Royan");
  });

  test("un fichier écarté du dépôt est nommé", async ({ page }) => {
    await ouvrirAccueil(page);
    await deposer(page, [
      { nom: "caisse mixte.csv", contenu: "jour,ca\n2024-01-01,3\n" },
      { nom: "notice.pdf", contenu: "%PDF-1.4" },
    ]);
    await expect(ligne(page, "caisse_mixte")).toBeVisible();
    await expect(page.getByText("notice.pdf").first()).toBeVisible({ timeout: 1000 });
  });

  test("un nom de projet trop long est refusé dès la création", async ({ page, client }) => {
    const nom = `Ventes ${"très ".repeat(20)}longues`;
    await ouvrirAccueil(page);
    await page.getByRole("main").getByRole("textbox", { name: "Nom du projet" }).fill(nom);
    await page.getByRole("button", { name: "Créer le projet" }).click();
    await expect(saisie(page).or(page.getByRole("main").getByRole("alert"))).toBeVisible();
    const longs = (await projets(client)).filter((p) => p.nom.length > 80);
    for (const { id, nom: confirmation } of longs)
      await client.action("supprimer_projet", { projet: id, confirmation });
    expect(longs).toEqual([]);
  });

  test("ouvrir un autre projet pendant une création n'est pas défait à sa fin", async ({
    page,
    bac,
    client,
  }) => {
    const projet = await creer(client, "Choisi entre-temps");
    // La création dure 20 s pour l'exemple riche : une seconde et demie suffit ici.
    await page.route(`${bac.agent}/runs/wait`, async (route) => {
      if (route.request().postData()?.includes("creer_exemple"))
        await new Promise((suite) => setTimeout(suite, 1500));
      await route.continue();
    });
    await ouvrirAccueil(page);
    const creation = page.waitForResponse(
      (r) => r.request().postData()?.includes("creer_exemple") ?? false,
    );
    await page.getByRole("button", { name: "Essayer avec un exemple" }).click();
    await ligne(page, projet).click();
    const titre = barre(page).getByRole("heading", { name: "Choisi entre-temps" });
    await expect(titre).toBeVisible();
    await (await creation).finished();
    await expect(barre(page).getByRole("heading", { name: /^Exemple/ })).toHaveCount(0);
    // L'adoption suit une relecture de la liste : le projet choisi doit tenir après elle.
    await page.waitForLoadState("networkidle");
    await expect(titre).toBeVisible({ timeout: 500 });
    // Le projet créé est annoncé, et dans la liste.
    await expect(
      page.getByRole("status").filter({ hasText: /Exemple : ventes.* créé/ }),
    ).toBeVisible();
    await versLesProjets(page);
    await expect(lignes(page, "Projets").filter({ hasText: "Exemple : ventes" })).not.toHaveCount(
      0,
    );
  });

  test("un nom de projet long ne pousse pas la colonne de l'accueil", async ({ page, client }) => {
    await creer(client, "W".repeat(80));
    await ouvrirAccueil(page);
    const bloc = page.getByRole("region", { name: "Tes projets" });
    await expect(bloc).toBeVisible();
    // `max-w-xl` : 576 px.
    expect((await bloc.boundingBox())!.width).toBeLessThanOrEqual(576);
  });
});

test.describe("agent injoignable", () => {
  test.use({ erreursAttendues: [/ERR_FAILED/] });

  test("l'accueil le dit, bloque les créations, et « Réessayer » les rend", async ({
    page,
    bac,
  }) => {
    await page.route(toutLAgent(bac), (route) => route.abort());
    await page.goto("/");
    await expect(page.getByText("L'agent ne répond pas", { exact: true })).toBeVisible();
    const exemple = page.getByRole("button", { name: "Essayer avec un exemple" });
    await expect(exemple).toBeDisabled();

    await page.unroute(toutLAgent(bac));
    await page.getByRole("button", { name: "Réessayer" }).click();
    await expect(exemple).toBeEnabled();
    await expect(page.getByText("L'agent ne répond pas", { exact: true })).toHaveCount(0);
  });

  test("« Réessayer » rend aussi la liste des projets", async ({ page, bac, client }) => {
    const projet = await creer(client, "Revenu après la panne");
    await page.route(toutLAgent(bac), (route) => route.abort());
    await page.goto("/");
    await expect(page.getByText("L'agent ne répond pas", { exact: true })).toBeVisible();
    await page.unroute(toutLAgent(bac));
    await page.getByRole("button", { name: "Réessayer" }).click();
    await expect(page.getByRole("button", { name: "Essayer avec un exemple" })).toBeEnabled();
    await expect(ligne(page, projet)).toBeVisible({ timeout: 1000 });
  });

  test("« Réessayer » rouvre le dernier projet", async ({ page, bac, client }) => {
    await ouvrirProjet(page, await creer(client, "Rouvert après la panne"));
    await page.route(toutLAgent(bac), (route) => route.abort());
    await page.reload();
    await expect(page.getByText("L'agent ne répond pas", { exact: true })).toBeVisible();
    await page.unroute(toutLAgent(bac));
    await page.getByRole("button", { name: "Réessayer" }).click();
    const titre = barre(page).getByRole("heading", { name: "Rouvert après la panne" });
    await expect(titre).toBeVisible({ timeout: 2000 });
    await expect(barre(page).getByRole("alert")).toHaveCount(0);
  });
});

// --- Projets ----------------------------------------------------------------------------------

test.describe("projets", () => {
  test("créer un projet au clavier, le renommer par F2, le retrouver après un rechargement", async ({
    page,
    client,
  }) => {
    await ouvrirAccueil(page);
    await barre(page).getByRole("button", { name: "Nouveau projet" }).press("Enter");
    await page.keyboard.type("Marges d'été");
    await page.keyboard.press("Enter");
    const retour = barre(page).getByRole("button", { name: "Projets", exact: true });
    await expect(retour).toBeFocused();
    await retour.press("Enter");
    await expect(ligne(page, "marges-d-ete")).toBeFocused();

    await page.keyboard.press("F2");
    await page.keyboard.type("Marges 2024");
    await page.keyboard.press("Enter");
    await expect(ligne(page, "marges-d-ete")).toContainText("Marges 2024");
    await expect.poll(async () => (await fiche(client, "marges-d-ete"))?.nom).toBe("Marges 2024");

    await page.reload();
    await expect(barre(page).getByRole("heading", { name: "Marges 2024" })).toBeVisible();
  });

  test("« Annuler » vide la saisie et l'erreur d'un nouveau projet", async ({ page }) => {
    await ouvrirAccueil(page);
    const nouveau = barre(page).getByRole("button", { name: "Nouveau projet" });
    await nouveau.click();
    await page.keyboard.type("???");
    await page.keyboard.press("Enter");
    await expect(barre(page).getByRole("alert")).toContainText("au moins une lettre");
    await barre(page).getByRole("button", { name: "Annuler" }).click();
    await nouveau.click();
    await expect(barre(page).getByRole("textbox", { name: "Nom du projet" })).toHaveValue("");
    await expect(barre(page).getByRole("alert")).toHaveCount(0);
  });

  test("épingler deux projets et changer leur ordre au clavier", async ({ page, client }) => {
    const [un, deux] = [await creer(client, "Ordre un"), await creer(client, "Ordre deux")];
    const nosLignes = async () =>
      (await ordre(lignes(page, "Projets"))).filter((id) => id === un || id === deux);
    await ouvrirAccueil(page);
    await menu(page, un, "Épingler");
    await expect(ligne(page, un)).toContainText("Épinglé");
    await menu(page, deux, "Épingler");
    await expect(ligne(page, deux)).toContainText("Épinglé");
    expect(await nosLignes()).toEqual([deux, un]);

    await ligne(page, deux).focus();
    await page.keyboard.press("Alt+ArrowDown");
    await expect.poll(nosLignes).toEqual([un, deux]);
    await expect(ligne(page, deux)).toBeFocused();
    await expect
      .poll(async () => (await fiche(client, deux)) as { ordre?: string })
      .toHaveProperty("ordre");

    await page.reload();
    await expect.poll(nosLignes).toEqual([un, deux]);
    for (const projet of [un, deux])
      await client.action("definir_etat_projet", { projet, epingle: false });
  });

  test("glisser un projet au-dessus du filet l'épingle", async ({ page, client }) => {
    const repere = await creer(client, "Repère épinglé");
    await client.action("definir_etat_projet", { projet: repere, epingle: true });
    const glisse = await creer(client, "Projet glissé");
    await ouvrirAccueil(page);
    await expect(ligne(page, repere)).toBeVisible();
    const depart = (await ligne(page, glisse).boundingBox())!;
    const cible = (await ligne(page, repere).boundingBox())!;
    const x = depart.x + 60;
    await page.mouse.move(x, depart.y + 20);
    await page.mouse.down();
    await page.mouse.move(x, depart.y + 8, { steps: 3 });
    await page.mouse.move(x, cible.y + 10, { steps: 10 });
    await page.mouse.up();
    await expect.poll(async () => (await fiche(client, glisse))?.epingle).toBe(true);
    // Lâcher la ligne ne l'ouvre pas.
    await expect(page.getByRole("heading", { name: "Constat" })).toBeVisible();
    for (const projet of [repere, glisse])
      await client.action("definir_etat_projet", { projet, epingle: false });
  });

  test("archiver un projet, annuler, puis le désarchiver depuis sa vue", async ({
    page,
    client,
  }) => {
    const projet = await creer(client, "À ranger");
    await creer(client, "Reste affiché"); // la liste ne se vide pas, même joué seul
    await ouvrirAccueil(page);
    await menu(page, projet, "Archiver");
    await expect(ligne(page, projet)).toHaveCount(0);
    await barre(page).getByRole("button", { name: "Annuler" }).click();
    await expect(ligne(page, projet)).toBeVisible();

    await menu(page, projet, "Archiver");
    await expect.poll(async () => (await fiche(client, projet))?.archive).toBe(true);
    await page.reload();
    await expect(lignes(page, "Projets").first()).toBeVisible();
    await expect(ligne(page, projet)).toHaveCount(0);
    await barre(page)
      .getByRole("button", { name: /archivé/ })
      .click();
    await menu(page, projet, "Désarchiver");
    await expect.poll(async () => (await fiche(client, projet))?.archive).toBe(false);
  });

  test("supprimer un projet exige son nom exact et le met à la corbeille", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await creer(client, "À jeter");
    await ouvrirProjet(page, projet);
    await versLesProjets(page);
    await menu(page, projet, "Supprimer…");
    const supprimer = boite(page).getByRole("button", { name: "Supprimer" });
    await boite(page).getByRole("textbox").fill("à jeter");
    await expect(supprimer).toBeDisabled();
    await boite(page).getByRole("textbox").fill("À jeter");
    await supprimer.click();

    await expect(page.getByRole("heading", { name: "Constat" })).toBeVisible();
    await expect(ligne(page, projet)).toHaveCount(0);
    expect(await fiche(client, projet)).toBeUndefined();
    expect((await corbeille(bac)).some((nom) => nom.startsWith(`${projet}-`))).toBe(true);
  });

  test("un projet recréé sous le même nom ne reprend pas les conversations de l'ancien", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await creer(client, "Dossier confidentiel");
    await fil(bac, projet, "Conversation de l'ancien projet");
    await ouvrirProjet(page, projet);
    await versLesProjets(page);
    await menu(page, projet, "Supprimer…");
    await expect(boite(page)).toContainText("Ses conversations ne seront plus listées");
    await boite(page).getByRole("textbox").fill("Dossier confidentiel");
    await boite(page).getByRole("button", { name: "Supprimer" }).click();
    await expect(ligne(page, projet)).toHaveCount(0);

    await ouvrirProjet(page, await creer(client, "Dossier confidentiel"));
    await expect(ajouterSource(page)).toBeVisible();
    await expect(barre(page).getByText("Aucune conversation pour l'instant.")).toBeVisible({
      timeout: 1000,
    });
  });

  test("la ligne d'un projet compte le support qui vient d'être composé", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Compte des supports");
    await ouvrirProjet(page, projet);
    await envoyer(page, "Fais un support des ventes", "Le support est publié");
    await versLesProjets(page);
    await expect(ligne(page, projet)).toContainText("1 conversation");
    await expect(ligne(page, projet)).toContainText("1 support", { timeout: 1000 });
  });
});

// --- Conversations ----------------------------------------------------------------------------

test.describe("conversations de la barre", () => {
  test("renommer, archiver puis annuler, et supprimer une conversation", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await creer(client, "Gestes sur les fils");
    const [garde, jete] = [await fil(bac, projet, "À garder"), await fil(bac, projet, "À jeter")];
    await ouvrirProjet(page, projet);
    await ligne(page, garde).focus();
    await page.keyboard.press("F2");
    await page.keyboard.type("Abandonné");
    await page.keyboard.press("Escape");
    await expect(ligne(page, garde)).toContainText("À garder");
    await expect(ligne(page, garde)).toBeFocused();
    await menu(page, garde, "Renommer");
    await page
      .getByRole("textbox", { name: "Nouveau titre de la conversation" })
      .fill("  Été   24 ");
    await page.keyboard.press("Enter");
    await expect(ligne(page, garde)).toContainText("Été 24");
    expect(await metadonnees(bac, garde)).toMatchObject({ titre: "Été 24", titre_saisi: true });

    await menu(page, garde, "Archiver");
    await expect(ligne(page, garde)).toHaveCount(0);
    expect((await metadonnees(bac, garde)).archive).toBe(true);
    await barre(page).getByRole("button", { name: "Annuler" }).click();
    await expect(ligne(page, garde)).toBeVisible();
    expect((await metadonnees(bac, garde)).archive).toBe(false);

    await menu(page, jete, "Supprimer");
    await boite(page).getByRole("button", { name: "Supprimer" }).click();
    await expect(ligne(page, jete)).toHaveCount(0);
    expect((await lireFil(bac, jete)).status).toBe(404);
    await page.reload();
    await expect(lignes(page, "Conversations")).toHaveCount(1);
  });

  test("Entrée dans le filtre retrouve une conversation par le texte de ses messages", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Recherche dans les messages");
    const { fil: trouve } = await client.demander(projet, "bonjour");
    await fil(bac, projet, "Autre sujet");
    await ouvrirProjet(page, projet);
    const filtre = barre(page).getByRole("searchbox", { name: "Filtrer les conversations" });
    await filtre.fill("tu");
    await filtre.press("Enter");
    await expect(barre(page).getByText("Tape au moins 3 caractères")).toBeVisible();
    await filtre.fill("regarder dans tes ventes");
    await filtre.press("Enter");
    await expect(barre(page).getByText("1 conversation trouvée.")).toBeVisible();
    await barre(page)
      .getByRole("button", { name: /Que veux-tu regarder/ })
      .click();
    await expect(
      page.getByRole("list", { name: "Messages", exact: true }).getByText("Que veux-tu regarder"),
    ).toBeVisible();
    await filtre.fill("");
    await expect(ligne(page, trouve)).toHaveAttribute("aria-current", "true");
  });

  test("une conversation épinglée reste en tête au-delà de trente", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await creer(client, "Beaucoup de fils");
    const epinglee = await fil(bac, projet, "Référence épinglée", { epingle: true });
    for (let i = 1; i <= 30; i += 1) await fil(bac, projet, `Fil ${i}`);
    await ouvrirProjet(page, projet);
    await expect(barre(page).getByRole("button", { name: "Voir plus" })).toBeVisible();
    expect((await ordre(lignes(page, "Conversations")))[0]).toBe(epinglee);
  });

  test("au-delà de trente, le compteur dit le vrai nombre et le filtre propose la suite", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await creer(client, "Deux pages de fils");
    const ancien = await fil(bac, projet, "Marge par canal");
    const epinglee = await fil(bac, projet, "Référence", { epingle: true });
    for (let i = 1; i <= 33; i += 1) await fil(bac, projet, `Fil ${i}`);
    await ouvrirProjet(page, projet);
    await expect(barre(page).getByRole("button", { name: "Conversations 35" })).toBeVisible();
    const filtre = barre(page).getByRole("searchbox", { name: "Filtrer les conversations" });
    await filtre.fill("marge");
    await expect(barre(page).getByText("dans les conversations déjà chargées")).toBeVisible();
    await barre(page).getByRole("button", { name: "Voir plus" }).click();
    await expect(ligne(page, ancien)).toBeVisible();
    // La page suivante ne saute aucune conversation, et l'épinglée n'est pas en double.
    await filtre.fill("");
    await expect(lignes(page, "Conversations")).toHaveCount(35);
    expect((await ordre(lignes(page, "Conversations")))[0]).toBe(epinglee);
  });

  test("groupe replié, une recherche montre quand même ses résultats", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await creer(client, "Groupe replié");
    const trouve = await fil(bac, projet, "Marge par canal");
    await ouvrirProjet(page, projet);
    await expect(ligne(page, trouve)).toBeVisible();
    await barre(page).getByRole("button", { name: "Conversations 1" }).click();
    await expect(ligne(page, trouve)).toHaveCount(0);
    const filtre = barre(page).getByRole("searchbox", { name: "Filtrer les conversations" });
    await filtre.fill("marge");
    await expect(ligne(page, trouve)).toBeVisible();
    await filtre.press("Enter");
    await expect(barre(page).getByText("Aucune conversation ne contient ce texte.")).toBeVisible();
    // Champ vidé : le groupe reprend l'état choisi.
    await filtre.fill("");
    await expect(ligne(page, trouve)).toHaveCount(0);
  });

  test("le filtre des conversations ne suit pas d'un projet à l'autre", async ({
    page,
    client,
    bac,
  }) => {
    const [premier, second] = [await creer(client, "Filtré"), await creer(client, "Non filtré")];
    await fil(bac, premier, "Marge par canal");
    const attendu = await fil(bac, second, "Stock de janvier");
    await ouvrirProjet(page, premier);
    await barre(page).getByRole("searchbox", { name: "Filtrer les conversations" }).fill("marge");
    await versLesProjets(page);
    await ligne(page, second).click();
    await expect(ajouterSource(page)).toBeVisible();
    await expect(barre(page).getByRole("button", { name: "Conversations 1" })).toBeVisible();
    await expect(ligne(page, attendu)).toBeVisible({ timeout: 1000 });
  });
});

// --- Pendant un tour --------------------------------------------------------------------------

test.describe("gestes pendant un tour de l'agent", () => {
  test("supprimer une conversation arrête son tour", async ({ page, client, bac }) => {
    bac.modele.ajouter([
      { quand: "tour à jeter", etapes: [{ attente: 6000, texte: "Trop tard." }] },
    ]);
    const projet = await client.exemple("Tour supprimé");
    await ouvrirProjet(page, projet);
    await saisie(page).fill("Un tour à jeter");
    await saisie(page).press("Enter");
    await expect(barre(page).getByText("tour en cours")).toBeVisible();
    const [id] = await ordre(lignes(page, "Conversations"));
    await menu(page, id!, "Supprimer");
    await boite(page).getByRole("button", { name: "Supprimer" }).click();
    await expect(ligne(page, id!)).toHaveCount(0);

    const debut = Date.now();
    await creer(client, "Écrit après la suppression");
    expect(Date.now() - debut).toBeLessThan(2500);
  });
});

// --- Focus après une suppression --------------------------------------------------------------

test.describe("focus après une suppression", () => {
  async function supprimer(page: Page, id: string, nom?: string) {
    await menu(page, id, "Supprimer");
    if (nom) await boite(page).getByRole("textbox").fill(nom);
    await boite(page).getByRole("button", { name: "Supprimer" }).click();
    await expect(ligne(page, id)).toHaveCount(0);
    await expect(boite(page)).toHaveCount(0);
  }

  test("il passe à la ligne voisine, puis au titre du groupe", async ({ page, client, bac }) => {
    const projet = await client.projetAvec("Focus gardé", "alpha.csv", "a,b\n1,2\n");
    await client.action("ajouter_source", {
      projet,
      nom_fichier: "beta.csv",
      contenu_b64: Buffer.from("a,b\n1,2\n").toString("base64"),
    });
    const [ancien, recent] = [await fil(bac, projet, "Un"), await fil(bac, projet, "Deux")];
    await ouvrirProjet(page, projet);

    await supprimer(page, recent);
    await expect(ligne(page, ancien)).toBeFocused();
    await supprimer(page, ancien);
    await expect(barre(page).getByRole("button", { name: "Conversations 0" })).toBeFocused();

    // La dernière ligne n'a pas de suivante : le focus va à la précédente.
    await supprimer(page, "alpha");
    await expect(ligne(page, "beta")).toBeFocused();
    await supprimer(page, "beta");
    await expect(barre(page).getByRole("button", { name: "Sources 0" })).toBeFocused();
  });

  test("supprimer le projet ouvert rend le focus à une ligne de la liste", async ({
    page,
    client,
  }) => {
    await creer(client, "Voisin qui reste");
    const projet = await creer(client, "Ouvert puis supprimé");
    await ouvrirProjet(page, projet);
    await versLesProjets(page);
    await supprimer(page, projet, "Ouvert puis supprimé");
    await expect(barre(page).locator("[data-ligne]:focus")).toHaveCount(1);
  });
});

// --- Sources et dépôt (les lignes des supports : `support.e2e.ts`) ----------------------------

test.describe("sources", () => {
  test("déposer, archiver, redéposer une archivée et la supprimer", async ({ page, client }) => {
    const projet = await creer(client, "Cycle d'une source");
    await ouvrirProjet(page, projet);
    const champ = barre(page).getByLabel("Choisir des fichiers à ajouter comme sources");
    await champ.setInputFiles([csv("stock.csv", "ref,qte\nA,1\nB,2\n"), csv("creux.csv", "")]);
    await expect(compteRendu(page)).toContainText("stock.csv : ajouté");
    await expect(compteRendu(page)).toContainText("creux.csv : Le fichier est vide.");

    await menu(page, "stock", "Archiver");
    await expect(ligne(page, "stock")).toHaveCount(0);
    await champ.setInputFiles([csv("stock.csv", "ref,qte\nA,1\nB,2\nC,3\n")]);
    await expect(compteRendu(page)).toContainText("La source « stock » est archivée");
    await barre(page).getByRole("button", { name: "1 archivée" }).click();
    await menu(page, "stock", "Désarchiver");
    await expect(liste(page, "Sources").locator('[data-ligne="stock"]')).toContainText("3 lignes");

    await menu(page, "stock", "Supprimer");
    await boite(page).getByRole("button", { name: "Supprimer" }).click();
    await expect(barre(page).getByText("Aucune source.")).toBeVisible();
    await expect(client.fichier(projet, "sources", "stock.csv")).rejects.toThrow("ENOENT");
  });

  test("une source liée suit son fichier, survit à sa perte, puis se délie", async ({
    page,
    client,
    bac,
  }) => {
    const maison = path.join(bac.dossier, "maison");
    await writeFile(path.join(maison, "caisse.csv"), "jour,ca\n2024-01-01,1\n2024-01-02,2\n");
    const projet = await creer(client, "Fichier suivi");
    await ouvrirProjet(page, projet);
    await barre(page).getByRole("button", { name: "Lier un fichier de ce poste" }).click();
    const chemin = barre(page).getByRole("textbox", { name: "Chemin du fichier CSV" });
    await chemin.fill("~/absent.csv");
    await chemin.press("Enter");
    await expect(barre(page).getByRole("alert")).toContainText("fichier introuvable");
    await expect(chemin).toHaveValue("~/absent.csv");
    await chemin.fill("~/caisse.csv");
    await chemin.press("Enter");
    await expect(ligne(page, "caisse")).toContainText("2 lignes");
    await expect(ligne(page, "caisse")).toContainText("Liée à un fichier");

    const retourSurLaFenetre = () => page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await writeFile(
      path.join(maison, "caisse.csv"),
      "jour,ca\n2024-01-01,1\n2024-01-02,2\n2024-01-03,3\n",
    );
    await retourSurLaFenetre();
    await expect(ligne(page, "caisse")).toContainText("3 lignes");
    await expect(compteRendu(page)).toContainText("mise à jour depuis le fichier lié");
    await rename(path.join(maison, "caisse.csv"), path.join(maison, "partie.csv"));
    await retourSurLaFenetre();
    await expect(compteRendu(page)).toContainText("« caisse.csv » : fichier introuvable");
    await expect(ligne(page, "caisse")).toContainText("3 lignes");

    await menu(page, "caisse", "Délier");
    await expect(ligne(page, "caisse")).not.toContainText("Liée à un fichier");
    expect(JSON.parse(await client.fichier(projet, "liens.json"))).toEqual({});
  });

  test("lâcher une source sur « Déposer ici pour épingler » l'épingle", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec("Zone d'épingle", "alpha.csv", "a,b\n1,2\n3,4\n");
    await client.action("ajouter_source", {
      projet,
      nom_fichier: "zeta.csv",
      contenu_b64: Buffer.from("a,b\n1,2\n3,4\n").toString("base64"),
    });
    await ouvrirProjet(page, projet);
    await expect(lignes(page, "Sources")).toHaveCount(2);
    const depart = (await ligne(page, "alpha").boundingBox())!;
    await page.mouse.move(depart.x + 80, depart.y + 15);
    await page.mouse.down();
    await page.mouse.move(depart.x + 80, depart.y + 2, { steps: 3 });
    const zone = (await barre(page).getByText("Déposer ici pour épingler").boundingBox())!;
    await page.mouse.move(depart.x + 80, zone.y + zone.height / 2, { steps: 10 });
    await page.mouse.up();
    await expect(ligne(page, "alpha")).toContainText("Épinglée", { timeout: 2000 });
  });

  test("la taille d'une source s'accorde au singulier", async ({ page, client }) => {
    await ouvrirProjet(page, await client.projetAvec("Une seule ligne", "seule.csv", "a\n1\n"));
    await expect(ligne(page, "seule")).toContainText("1 ligne, 1 colonne", { timeout: 2000 });
    await expect(ligne(page, "seule")).not.toContainText("colonnes");
  });

  test("un fichier lâché dans un projet se joint au message sans rien déposer", async ({
    page,
    client,
  }) => {
    const projet = await creer(client, "Dépôt partout");
    await ouvrirProjet(page, projet);
    await deposer(page, [
      { nom: "joint.csv", contenu: "a,b\n1,2\n" },
      { nom: "archive.zip", contenu: "x" },
    ]);
    const conversation = page.getByRole("main");
    await expect(conversation.getByText("joint.csv")).toBeVisible();
    await expect(conversation.getByText("Format non pris en charge").first()).toBeVisible();
    const ouvert = await client.lire<{ sources: unknown[] }>("ouvrir", { projet });
    expect(ouvert.sources).toEqual([]);
  });
});

// --- Barre selon la largeur -------------------------------------------------------------------

test("barre : bande d'icônes à 1200 px, superposée à 800 px, dépliée à la main", async ({
  page,
  client,
}) => {
  const projet = await creer(client, "Largeurs");
  await page.setViewportSize({ width: 1200, height: 800 });
  await ouvrirProjet(page, projet);
  const bande = page.getByRole("navigation", { name: "Barre du projet repliée" });
  await expect(bande).toBeVisible();
  await expect(barre(page)).toHaveCount(0);
  await bande.getByRole("button", { name: "Déplier la barre du projet" }).click();
  await expect(barre(page)).toBeVisible();
  await page.keyboard.press("ControlOrMeta+\\");
  await expect(bande).toBeVisible();

  await page.setViewportSize({ width: 800, height: 800 });
  const ouvrir = page.getByRole("button", { name: "Ouvrir la barre du projet" });
  await ouvrir.click();
  await expect(barre(page).getByRole("button", { name: "Projets", exact: true })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(barre(page)).toHaveCount(0);
  await expect(ouvrir).toBeFocused();
});
