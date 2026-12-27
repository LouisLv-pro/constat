// Le tour de conversation : saisie, file, arrêt, reprise, erreurs, preuves, avis et défilement.
import type { Page } from "@playwright/test";
import type { ClientBac } from "./bac/client.ts";
import type { Scenario } from "./bac/fauxModele.ts";
import type { Bac } from "./bac/pile.ts";
import { envoyer, expect, messages, ouvrirProjet, saisie, test, toutLAgent } from "./essai.ts";

/** Un défaut connu échoue vite : la page est déjà stable quand on vérifie. */
const VITE = { timeout: 2_500 };

const LENT: Scenario = {
  quand: "tour lent",
  etapes: [{ attente: 1_200, texte: "Fin du tour lent." }],
};
const FLUX: Scenario = {
  quand: "flux lent",
  etapes: [
    { pause: 90, texte: "Début du flux, puis encore des mots, un à un, jusqu'à la fin du flux." },
  ],
};

/** Même début, une quinzaine de secondes : l'arrêt arrive avant la fin, même sur un poste chargé. */
const FLUX_A_ARRETER: Scenario = {
  quand: "flux lent",
  etapes: [
    { pause: 90, texte: `Début du flux, puis encore des mots, ${"un à un, ".repeat(60)}enfin.` },
  ],
};

/** « déroule » : une réponse de `nombre` paragraphes, plus haute que la vue. */
const lignes = (nombre: number): Scenario => ({
  quand: "déroule",
  etapes: [
    {
      pause: 5,
      texte: Array.from(
        { length: nombre },
        (_, i) => `Ligne ${i + 1} de la longue réponse.\n\n`,
      ).join(""),
    },
  ],
});

const bouton = (page: Page, nom: string | RegExp) => page.getByRole("button", { name: nom });
const bulle = (page: Page, texte: string) => messages(page).getByText(texte, { exact: true });
const enAttente = (page: Page) => page.getByRole("region", { name: "File de messages" });

async function poster(page: Page, texte: string) {
  await saisie(page).fill(texte);
  await saisie(page).press("Enter");
}

/** Colle un texte dans la saisie, comme depuis un tableur. */
const coller = (page: Page, texte: string) =>
  saisie(page).evaluate((champ, colle) => {
    const donnees = new DataTransfer();
    donnees.setData("text/plain", colle);
    champ.dispatchEvent(
      new ClipboardEvent("paste", { clipboardData: donnees, bubbles: true, cancelable: true }),
    );
  }, texte);

const finDuTour = (page: Page) => expect(bouton(page, "Arrêter")).toHaveCount(0);

/** « Arrêter » ne répond que 300 ms après la bascule depuis « Envoyer ». */
async function arreter(page: Page) {
  await expect(async () => {
    // Le tour peut finir entre les deux : sans délai, le clic attendrait un bouton qui ne revient pas.
    if ((await bouton(page, "Arrêter").count()) > 0)
      await bouton(page, "Arrêter").click({ timeout: 1_000 });
    await expect(bouton(page, "Arrêter")).toHaveCount(0, { timeout: 400 });
  }).toPass();
}

/** Les messages de l'utilisateur dans la dernière requête reçue par le modèle. */
const demandesRecues = (bac: Bac) =>
  (bac.modele.requetes().at(-1)?.messages ?? [])
    .filter((m) => m.role === "user" && !m.texte.trimStart().startsWith("<contexte_"))
    .map((m) => m.texte);

/** Position de la vue : distance au haut et au bas du fil, en pixels. */
const mesurerVue = (page: Page) =>
  messages(page)
    .locator("..")
    .evaluate((e) => ({
      haut: Math.round(e.scrollTop),
      reste: e.scrollHeight - e.scrollTop - e.clientHeight,
    }));

const barre = (page: Page) => page.getByRole("complementary", { name: "Projet" });
const nouvelle = (page: Page) => bouton(page, "Nouvelle conversation").first().click();

test.describe("saisie", () => {
  test("deux lignes survivent en brouillon, partent avec Entrée et restent dans le fil", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Saisie sur deux lignes"));
    await saisie(page).pressSequentially("Bonjour");
    await saisie(page).press("Shift+Enter");
    await saisie(page).pressSequentially("à toi");
    await page.reload();
    await expect(saisie(page)).toHaveValue("Bonjour\nà toi");

    await saisie(page).press("Enter");
    await expect(saisie(page)).toHaveValue("");
    await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
    await page.reload();
    const envoye = messages(page).getByText("à toi");
    await expect(envoye).toBeVisible();
    expect(await envoye.evaluate((e) => (e as HTMLElement).innerText)).toBe("Bonjour\nà toi");
    await expect(saisie(page)).toHaveValue("");
  });

  test("un brouillon tapé dans un fil neuf revient dans ce fil après un rechargement", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Brouillon du fil"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await saisie(page).fill("La suite de mon idée");
    await page.reload();
    await expect(bulle(page, "Bonjour")).toBeVisible();
    await expect(saisie(page)).toHaveValue("La suite de mon idée", VITE);
  });

  test("un long paragraphe sans retour à la ligne agrandit la zone", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Long paragraphe"));
    await saisie(page).fill("Pourquoi les ventes de Lyon progressent-elles ? ".repeat(8).trim());
    const cache = () => saisie(page).evaluate((e) => e.scrollHeight - e.clientHeight);
    await expect.poll(cache, VITE).toBeLessThanOrEqual(1);
  });

  test("un mot très long reste dans la colonne de la conversation", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Mot très long"));
    const adresse = `https://exemple.test/${"a".repeat(300)}`;
    await envoyer(page, adresse, "Réponse du faux modèle");
    const colonne = (await messages(page).boundingBox())!;
    const boite = (await bulle(page, adresse).boundingBox())!;
    expect(boite.x).toBeGreaterThanOrEqual(colonne.x);
  });

  test("la zone s'arrête à huit lignes, puis défile", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Huit lignes au plus"));
    const lignes = () =>
      saisie(page).evaluate((e) => {
        const style = getComputedStyle(e);
        const marges = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
        return Math.round(((e.clientHeight - marges) / parseFloat(style.lineHeight)) * 10) / 10;
      });
    expect(await lignes()).toBe(1);
    await saisie(page).fill("Pourquoi les ventes de Lyon progressent-elles ? ".repeat(60).trim());
    await expect.poll(lignes, VITE).toBe(8);
    expect(await saisie(page).evaluate((e) => e.scrollHeight > e.clientHeight)).toBe(true);
  });

  test("un mot très long dans la file laisse ses boutons à l'écran", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([LENT]);
    await ouvrirProjet(page, await client.exemple("Mot très long en file"));
    await poster(page, "tour lent");
    await poster(page, `https://exemple.test/${"a".repeat(300)}`);
    await expect(bouton(page, "Supprimer le message 1 de la file")).toBeInViewport(VITE);
  });

  test("« Coller quand même » rend le focus au champ, curseur après le texte collé", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Collage malgré tout"));
    await saisie(page).fill("avant après");
    await saisie(page).evaluate((e) => (e as HTMLTextAreaElement).setSelectionRange(6, 6));
    const tableau = Array.from({ length: 300 }, (_, i) => `2024-01;région ${i};${i * 10}`);
    await coller(page, tableau.join("\n"));
    await bouton(page, "Coller quand même").click();
    await expect(saisie(page)).toBeFocused(VITE);
    await page.keyboard.type("ICI ");
    await expect(saisie(page)).toHaveValue(`avant ${tableau.join("\n")}ICI après`);
  });

  test("un tableau collé devient une source, sans toucher au message", async ({ page, client }) => {
    const projet = await client.exemple("Collage d'un tableau");
    await ouvrirProjet(page, projet);
    await saisie(page).fill("Regarde ceci");
    const donneesCollees = Array.from({ length: 300 }, (_, i) => `2024-01;région ${i};${i * 10}`);
    await coller(page, ["mois;region;ca", ...donneesCollees].join("\n"));
    const boite = page.getByRole("dialog", { name: "Ce collage ressemble à un tableau" });
    await expect(boite.getByText("301 lignes, 3 colonnes")).toBeVisible();
    await boite.getByRole("textbox", { name: "Nom de la source" }).fill("regions");
    await boite.getByRole("button", { name: "Enregistrer comme source" }).click();
    await expect(boite).toHaveCount(0);
    await expect(barre(page).getByText("regions.csv")).toBeVisible();
    await expect(barre(page).getByText("300 lignes, 3 colonnes")).toBeVisible();
    await expect(saisie(page)).toHaveValue("Regarde ceci", VITE);
  });
});

test.describe("file de messages", () => {
  test("un message modifié et un message retiré : la file part dans l'ordre", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([LENT]);
    await ouvrirProjet(page, await client.exemple("File en ordre"));
    await poster(page, "tour lent");
    for (const texte of ["Bonjour un", "Bonjour deux", "Bonjour trois"]) await poster(page, texte);
    await expect(enAttente(page).getByText("3 messages en attente")).toBeVisible();
    await bouton(page, "Supprimer le message 1 de la file").click();
    await bouton(page, "Modifier le message 2 de la file").click();
    const champ = page.getByRole("textbox", { name: "Modifier le message 2 de la file" });
    await champ.fill("Bonjour trois corrigé");
    await champ.press("Enter");

    await expect
      .poll(() => demandesRecues(bac))
      .toEqual(["tour lent", "Bonjour deux", "Bonjour trois corrigé"]);
    await expect(enAttente(page)).toHaveCount(0);
  });

  test("modifier un message pendant que la file avance n'écrase pas le suivant", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([LENT]);
    await ouvrirProjet(page, await client.exemple("File qui avance"));
    await poster(page, "tour lent");
    await poster(page, "Bonjour, réponds en tour lent");
    await poster(page, "Bonjour à garder");
    await bouton(page, "Modifier le message 1 de la file").click();
    await enAttente(page).getByRole("textbox").fill("Bonjour corrigé");
    await expect(messages(page).getByText("Fin du tour lent.").first()).toBeVisible();
    // Le message part, ou l'édition le retient : les deux conviennent, le suivant reste intact.
    await bulle(page, "Bonjour, réponds en tour lent")
      .waitFor({ timeout: 1_000 })
      .catch(() => undefined);
    const enregistrer = enAttente(page).getByRole("button", { name: "Enregistrer" });
    if (await enregistrer.isVisible()) await enregistrer.click();
    await expect(bulle(page, "Bonjour à garder")).toBeVisible({ timeout: 5_000 });
  });

  test("une file pleine refuse le sixième message, puis repart à la fin du tour", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([LENT]);
    await ouvrirProjet(page, await client.exemple("File pleine"));
    await poster(page, "tour lent");
    for (let i = 1; i <= 6; i++) await poster(page, `Bonjour ${i}`);
    await expect(page.getByRole("alert")).toContainText("La file est pleine (5 messages)");
    await expect(saisie(page)).toHaveValue("Bonjour 6");
    await expect(messages(page).getByText("Fin du tour lent.")).toBeVisible();
    await expect(bulle(page, "Bonjour 1")).toBeVisible(VITE);
  });

  test("« Arrêter » garde la file, « Envoyer la file » la relance", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([FLUX_A_ARRETER]);
    await ouvrirProjet(page, await client.exemple("Arrêt avec file"));
    await poster(page, "flux lent");
    await expect(messages(page).getByText("Début du flux")).toBeVisible();
    await poster(page, "Bonjour après l'arrêt");
    await arreter(page);
    await expect(enAttente(page).getByText("Bonjour après l'arrêt")).toBeVisible();
    await expect(bulle(page, "Bonjour après l'arrêt")).toHaveCount(0);

    await bouton(page, "Envoyer la file").click();
    await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
    await expect(enAttente(page)).toHaveCount(0);
  });
});

test.describe("reprise d'un message", () => {
  test("« Modifier » s'ouvre sur un message qui vient d'être envoyé", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Modifier en direct"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await bouton(page, "Modifier ce message").click();
    await expect(page.getByText("Tu modifies un message").first()).toBeVisible(VITE);
    await expect(saisie(page)).toHaveValue("Bonjour");
  });

  test("relancer un message modifié remplace la suite du fil", async ({ page, client, bac }) => {
    await ouvrirProjet(page, await client.exemple("Modifier et relancer"));
    await envoyer(page, "Bonjour un", "Que veux-tu regarder");
    await envoyer(page, "Bonjour deux", "Que veux-tu regarder");
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(2);
    await page.reload();
    await bouton(page, "Modifier ce message").first().click();
    await expect(saisie(page)).toHaveValue("Bonjour un");
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    await expect.soft(bulle(page, "Bonjour deux")).toHaveCount(0, VITE);
    expect(demandesRecues(bac)).toEqual(["Donne les ventes par ville"]);
  });

  test("« Réessayer » relance le message en panne sans le doubler", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([
      { quand: "météo", etapes: [{ erreur: { statut: 429, message: "Trop vite." } }] },
    ]);
    await ouvrirProjet(page, await client.exemple("Panne passagère"));
    await poster(page, "Et la météo ?");
    await expect(page.getByRole("alert")).toContainText("Quota atteint chez le fournisseur");
    bac.modele.ajouter([{ quand: "météo", etapes: [{ texte: "Grand soleil." }] }]);
    await bouton(page, "Réessayer").click();
    await expect(messages(page).getByText("Grand soleil.")).toBeVisible();
    await expect(page.getByRole("alert")).toHaveCount(0);
    await page.reload();
    await expect(messages(page).getByText("Grand soleil.")).toBeVisible();
    await expect(bulle(page, "Et la météo ?")).toHaveCount(1);

    // Une clé refusée ne se réessaie pas, et se dit encore à la réouverture du fil.
    await poster(page, "clé refusée");
    const alerte = page.getByRole("alert");
    await expect(alerte).toContainText("Le fournisseur refuse ta clé de modèle");
    await expect(bouton(page, "Réessayer")).toHaveCount(0);
    await page.reload();
    await expect(alerte).toContainText("Le fournisseur refuse ta clé de modèle");
  });

  test("après un refus d'outil, « Réessayer » repose la question au modèle", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Réessayer un refus"));
    await envoyer(page, "Lis le fichier interdit", "Cette lecture est refusée.");
    const avant = bac.modele.requetes().length;
    await bouton(page, "Réessayer").click();
    await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
    expect(bac.modele.requetes()[avant]!.messages.at(-1)!.role).toBe("user");
  });

  test("un tour sans aucune réponse le dit à l'utilisateur", async ({ page, client, bac }) => {
    bac.modele.ajouter([{ quand: "silence", etapes: [{ texte: "" }] }]);
    await ouvrirProjet(page, await client.exemple("Tour muet"));
    await poster(page, "silence");
    await expect(bouton(page, "Modifier ce message")).toBeVisible();
    await finDuTour(page);
    // Une phrase dans le fil ou une alerte sous la saisie : les deux conviennent, pas le silence.
    const dit = async () =>
      (await page.locator("form").getByRole("alert").count()) +
      (await messages(page).locator("p").count());
    await expect.poll(dit, VITE).toBeGreaterThan(0);
  });

  test("« Arrêter » garde le texte déjà écrit", async ({ page, client, bac }) => {
    bac.modele.ajouter([FLUX_A_ARRETER]);
    await ouvrirProjet(page, await client.exemple("Arrêt en plein flux"));
    await poster(page, "flux lent");
    await expect(messages(page).getByText("Début du flux, puis encore")).toBeVisible();
    await arreter(page);
    await expect(messages(page).getByText("Début du flux")).toBeVisible(VITE);
  });

  test("« Arrêter » après un rechargement arrête aussi le tour sur le serveur", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([FLUX_A_ARRETER]);
    await ouvrirProjet(page, await client.exemple("Arrêt après rechargement"));
    await poster(page, "flux lent");
    await expect(messages(page).getByText("Début du flux")).toBeVisible();
    await page.reload();
    await expect(bouton(page, "Arrêter")).toBeVisible();
    await arreter(page);
    const actifs = async () => {
      const fils = (await (
        await fetch(`${bac.agent}/threads/search`, {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ status: "busy" }),
        })
      ).json()) as unknown[];
      return fils.length;
    };
    await expect.poll(actifs, { timeout: 3_000 }).toBe(0);
    // Le serveur est libre : le message suivant n'attend pas la fin du tour arrêté.
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
  });

  test("après un rechargement, « Arrêter » ne clignote pas et un seul clic suffit", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([FLUX_A_ARRETER]);
    await ouvrirProjet(page, await client.exemple("Arrêt sans clignoter"));
    // Le serveur rejoue ces tours au rattachement : leurs fins ne sont pas celle du tour en cours.
    for (let i = 0; i < 4; i++) await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    await poster(page, "flux lent");
    await expect(messages(page).getByText("Début du flux")).toBeVisible();
    await page.addInitScript(() => {
      const etats: string[] = [];
      Object.assign(window, { etats });
      const image = () => {
        const etat = document.querySelector('button[aria-label="Arrêter"]') ? "arrêter" : "envoyer";
        if (etats.at(-1) !== etat) etats.push(etat);
        requestAnimationFrame(image);
      };
      requestAnimationFrame(image);
    });
    await page.reload();
    await expect(bouton(page, "Arrêter")).toBeVisible();
    await page.waitForTimeout(1_000);
    expect(await page.evaluate(() => (window as unknown as { etats: string[] }).etats)).toEqual([
      "envoyer",
      "arrêter",
    ]);
    await bouton(page, "Arrêter").click();
    await expect(bouton(page, "Arrêter")).toHaveCount(0);
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
  });

  test("un arrêt se dit, et le texte gardé reste à sa place au message suivant", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([FLUX_A_ARRETER]);
    await ouvrirProjet(page, await client.exemple("Arrêt annoncé"));
    await poster(page, "flux lent");
    await expect(messages(page).getByText("Début du flux, puis encore")).toBeVisible();
    await arreter(page);
    await expect(messages(page).getByText("Arrêté", { exact: true })).toBeVisible(VITE);
    const annonce = page
      .getByRole("region", { name: "Conversation", exact: true })
      .getByRole("status")
      .first();
    await expect(annonce).toContainText("Tour arrêté");
    await expect(annonce).not.toContainText("Réponse terminée");

    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await expect(messages(page).getByText("Début du flux")).toHaveCount(1);
    const lignes = await messages(page).getByRole("listitem").allInnerTexts();
    const rang = (texte: string) => lignes.findIndex((ligne) => ligne.includes(texte));
    expect(rang("Début du flux")).toBeLessThan(rang("Bonjour"));
  });

  test("le texte arrêté est encore là au retour d'une autre conversation", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([FLUX_A_ARRETER]);
    await ouvrirProjet(page, await client.exemple("Arrêt et retour"));
    await poster(page, "flux lent");
    await expect(messages(page).getByText("Début du flux, puis encore")).toBeVisible();
    await arreter(page);
    await nouvelle(page);
    await expect(bulle(page, "flux lent")).toHaveCount(0);
    await barre(page)
      .getByRole("button", { name: /^flux lent/ })
      .click();
    await expect(messages(page).getByText("Début du flux")).toBeVisible();
    await expect(messages(page).getByText("Arrêté", { exact: true })).toBeVisible();
  });

  const arrete = (page: Page) => messages(page).getByText("Arrêté", { exact: true });

  test("une question arrêtée avant le premier mot, puis modifiée, n'est plus dite arrêtée", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([{ quand: "tour muet", etapes: [{ attente: 20_000, texte: "Fin." }] }]);
    await ouvrirProjet(page, await client.exemple("Arrêt avant le premier mot"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    const avant = bac.modele.requetes().length;
    await poster(page, "tour muet");
    await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
    await arreter(page);
    await expect(arrete(page)).toBeVisible();
    await bouton(page, "Modifier ce message").last().click();
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    await expect(arrete(page)).toHaveCount(0);
  });

  /** Lance un tour dans un autre fil : l'agent n'a qu'une file, le tour suivant attend sa fin. */
  async function occuperAgent(client: ClientBac, bac: Bac, projet: string) {
    bac.modele.ajouter([{ quand: "occupe", etapes: [{ attente: 4_000, texte: "Libre." }] }]);
    const avant = bac.modele.requetes().length;
    const fin = client.demander(projet, "occupe");
    await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
    return { fin };
  }
  /** Envoie la saisie et attend que l'agent ait pris le tour dans sa file. */
  async function posterEnAttente(page: Page, texte: string) {
    const pris = page.waitForResponse((reponse) => reponse.url().endsWith("/commands"));
    await poster(page, texte);
    await pris;
  }

  test("une question arrêtée dans la file de l'agent, puis corrigée, n'est plus dite arrêtée", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Arrêt dans la file");
    await ouvrirProjet(page, projet);
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    const { fin } = await occuperAgent(client, bac, projet);
    await posterEnAttente(page, "Bonjour deux");
    await arreter(page);
    await expect(arrete(page)).toBeVisible();
    await fin;
    await bouton(page, "Modifier ce message").last().click();
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    expect(demandesRecues(bac)).toEqual(["Bonjour", "Donne les ventes par ville"]);
    await expect(arrete(page)).toHaveCount(0);
  });

  test("une modification arrêtée dans la file de l'agent repart avec le message suivant", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Modification arrêtée");
    await ouvrirProjet(page, projet);
    await envoyer(page, "Bonjour un", "Que veux-tu regarder");
    await envoyer(page, "Bonjour deux", "Que veux-tu regarder");
    const { fin } = await occuperAgent(client, bac, projet);
    await bouton(page, "Modifier ce message").first().click();
    await posterEnAttente(page, "Bonjour un corrigé");
    await arreter(page);
    await fin;
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    expect(demandesRecues(bac)).toEqual(["Bonjour un corrigé", "Donne les ventes par ville"]);
    await page.reload();
    await expect(bulle(page, "Bonjour un corrigé")).toBeVisible();
    await expect(bulle(page, "Bonjour deux")).toHaveCount(0);
  });

  test("« Arrêter » pendant la lecture du point de reprise n'envoie rien", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Arrêt avant l'envoi"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    let repondre = () => {};
    const attente = new Promise<void>((suite) => (repondre = suite));
    await page.route(/\/threads\/[^/]+\/history/, async (route) => {
      await attente;
      await route.continue();
    });
    let partis = 0;
    page.on("request", (requete) => {
      if (requete.url().endsWith("/commands")) partis += 1;
    });
    await bouton(page, "Modifier ce message").click();
    await poster(page, "Donne les ventes par ville");
    await expect(bouton(page, "Arrêter")).toBeVisible();
    // Le raccourci agit tout de suite, là où le bouton attend 300 ms après l'envoi.
    await page.keyboard.press("ControlOrMeta+.");
    repondre();
    await finDuTour(page);
    // Rien n'est parti : la modification est rouverte avec son texte, le fil n'a pas changé.
    await expect(saisie(page)).toHaveValue("Donne les ventes par ville");
    await expect(page.getByRole("button", { name: "Annuler", exact: true })).toBeVisible();
    await expect(arrete(page)).toHaveCount(0);
    await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
    expect(partis).toBe(0);
  });
});

test.describe("création du fil", () => {
  test("quitter pendant la création : le message part, le brouillon d'ailleurs reste où il est", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Quitter pendant la création"));
    let creer = () => {};
    const attente = new Promise<void>((suite) => (creer = suite));
    await page.route(/\/threads$/, async (route) => {
      if (route.request().method() === "POST") await attente;
      await route.continue();
    });
    await poster(page, "Bonjour premier");
    await expect(bouton(page, "Arrêter")).toBeVisible();
    await nouvelle(page);
    await expect(bouton(page, "Arrêter")).toHaveCount(0);
    await saisie(page).fill("Mon brouillon de la seconde");
    creer();
    await expect.poll(() => demandesRecues(bac)).toEqual(["Bonjour premier"]);

    const ligne = barre(page).getByRole("button", { name: /^Bonjour premier/ });
    await expect(ligne).toBeVisible();
    await expect(saisie(page)).toHaveValue("Mon brouillon de la seconde");
    await expect(bulle(page, "Bonjour premier")).toHaveCount(0);
    await page.reload();
    await expect(saisie(page)).toHaveValue("Mon brouillon de la seconde");
    await ligne.click();
    await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
    await expect(bulle(page, "Bonjour premier")).toHaveCount(1);
    await expect(saisie(page)).toHaveValue("");
  });

  test("« Arrêter » pendant la création n'envoie rien et rend le texte, puis il part une fois", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Arrêt pendant la création"));
    let creer = () => {};
    const attente = new Promise<void>((suite) => (creer = suite));
    await page.route(/\/threads$/, async (route) => {
      if (route.request().method() === "POST") await attente;
      await route.continue();
    });
    const avant = bac.modele.requetes().length;
    await poster(page, "Bonjour premier");
    await expect(bouton(page, "Arrêter")).toBeVisible();
    await page.keyboard.press("ControlOrMeta+.");
    await saisie(page).fill("Une suite tapée pendant l'attente");
    creer();
    await expect(saisie(page)).toHaveValue("Bonjour premier\n\nUne suite tapée pendant l'attente");
    await expect(messages(page).getByText("Bonjour premier")).toHaveCount(0);
    expect(bac.modele.requetes()).toHaveLength(avant);
    await envoyer(page, "Bonjour premier", "Que veux-tu regarder");
    await expect(barre(page).getByRole("button", { name: /^Bonjour premier/ })).toHaveCount(1);
  });

  test("quitter pendant la lecture du point de reprise : la modification part, et remplace la suite", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Quitter une modification"));
    await envoyer(page, "Bonjour un", "Que veux-tu regarder");
    await envoyer(page, "Bonjour deux", "Que veux-tu regarder");
    let lire = () => {};
    const attente = new Promise<void>((suite) => (lire = suite));
    await page.route(/\/threads\/[^/]+\/history/, async (route) => {
      await attente;
      await route.continue();
    });
    await bouton(page, "Modifier ce message").first().click();
    await poster(page, "Donne les ventes par ville");
    await expect(bouton(page, "Arrêter")).toBeVisible();
    await nouvelle(page);
    await expect(bouton(page, "Arrêter")).toHaveCount(0);
    lire();
    await expect.poll(() => demandesRecues(bac)).toEqual(["Donne les ventes par ville"]);
    await barre(page)
      .getByRole("button", { name: /^Bonjour un/ })
      .click();
    await expect(messages(page).getByText("Lyon vend pour")).toBeVisible();
    await expect(messages(page).getByText("Bonjour")).toHaveCount(0);
  });
});

test.describe("tour en cours", () => {
  test("un rechargement en plein flux retrouve le tour, qui finit une seule fois", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([FLUX]);
    await ouvrirProjet(page, await client.exemple("Rechargement en plein flux"));
    await poster(page, "flux lent");
    await expect(messages(page).getByText("Début du flux")).toBeVisible();
    await page.reload();
    await expect(bouton(page, "Arrêter")).toBeVisible();
    await expect(messages(page).getByText("jusqu'à la fin du flux.")).toHaveCount(1);
    await finDuTour(page);
    await expect(bulle(page, "flux lent")).toHaveCount(1);
  });

  test("revenir sur un fil qui attend son tour montre le message, puis la réponse", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([LENT]);
    await ouvrirProjet(page, await client.exemple("Fil en attente"));
    await poster(page, "tour lent");
    await expect(bulle(page, "tour lent")).toBeVisible();
    await expect(barre(page).getByRole("button", { name: /^tour lent/ })).toBeVisible();
    await nouvelle(page);
    await poster(page, "Bonjour en attente");
    const ligne = barre(page).getByRole("button", { name: /^Bonjour en attente/ });
    await expect(ligne).toBeVisible();
    await nouvelle(page);
    await ligne.click();
    await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible({ timeout: 3_500 });
  });

  test("recharger un fil dont le nouveau message attend son tour le retrouve, puis la réponse", async ({
    page,
    client,
    bac,
  }) => {
    // Assez long pour envoyer, recharger et voir l'attente.
    bac.modele.ajouter([{ quand: "occupe l'agent", etapes: [{ attente: 7_000, texte: "Fini." }] }]);
    await ouvrirProjet(page, await client.exemple("Message en attente"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await nouvelle(page);
    await poster(page, "occupe l'agent");
    await expect(bulle(page, "occupe l'agent")).toBeVisible();
    await barre(page)
      .getByRole("button", { name: /^Bonjour/ })
      .click();
    await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
    const recu = page.waitForResponse((r) => r.url().endsWith("/commands") && r.ok());
    await poster(page, "Donne les ventes par ville");
    await expect(bulle(page, "Donne les ventes par ville")).toBeVisible();
    await recu;
    await page.reload();
    await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
    // Le serveur ne rend pas encore la question : l'attente se dit, au lieu d'un fil au repos.
    await expect(messages(page).getByText(/L'agent réfléchit/)).toBeVisible();
    await expect(bulle(page, "Donne les ventes par ville")).toBeVisible();
    await expect(messages(page).getByText("Lyon vend pour")).toBeVisible();
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(1);
  });

  test("fenêtre en arrière-plan : une notification dit la fin du tour, sans la réponse", async ({
    page,
    client,
  }) => {
    await page.addInitScript(() => {
      const recues: string[] = [];
      class FausseNotification {
        static permission = "granted";
        onclick: (() => void) | null = null;
        constructor(titre: string, options?: NotificationOptions) {
          recues.push(`${titre} : ${options?.body}`);
        }
        close() {}
      }
      Object.assign(window, { Notification: FausseNotification, recues });
      document.hasFocus = () => false;
    });
    await ouvrirProjet(page, await client.exemple("Notification"));
    await page.evaluate(() => {
      const cle = "constat:interface:v1";
      const etat = JSON.parse(localStorage.getItem(cle)!) as object;
      localStorage.setItem(cle, JSON.stringify({ ...etat, notifications: true }));
    });
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    await expect(page).toHaveTitle("✓ constat");
    const recues = await page.evaluate(() => (window as unknown as { recues: string[] }).recues);
    expect(recues).toEqual(["constat : Réponse prête"]);
    await page.evaluate(() => window.dispatchEvent(new Event("focus")));
    await expect(page).toHaveTitle("constat");
  });

  test("remonter le fil arrête le suivi, « Aller en bas » le reprend", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([lignes(120)]);
    await ouvrirProjet(page, await client.exemple("Défilement"));
    await poster(page, "déroule");
    await expect(messages(page).getByText("Ligne 40 de")).toBeAttached();
    const mesurer = () => mesurerVue(page);
    await page.mouse.move(860, 400);
    await page.mouse.wheel(0, 300);
    await expect.poll(async () => (await mesurer()).haut).toBeGreaterThan(200);
    await page.mouse.wheel(0, -150);
    await expect.poll(async () => (await mesurer()).haut).toBeLessThan(200);
    await expect(bouton(page, "Aller en bas")).toBeVisible();
    const { haut } = await mesurer();
    await expect(messages(page).getByText("Ligne 80 de")).toBeAttached();
    expect((await mesurer()).haut).toBe(haut);

    await bouton(page, "Aller en bas").click();
    await expect(bouton(page, "Aller en bas")).toHaveCount(0);
    await expect(messages(page).getByText("Ligne 120 de")).toBeInViewport();
  });

  test("en suivant le bas du fil, la vue reste en bas quand le tour finit", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([lignes(120)]);
    await ouvrirProjet(page, await client.exemple("Fin du tour en bas"));
    await poster(page, "déroule");
    await expect(messages(page).getByText("Ligne 35 de")).toBeAttached();
    await page.mouse.move(860, 400);
    await page.mouse.wheel(0, 300);
    await expect.poll(async () => (await mesurerVue(page)).haut).toBeGreaterThan(100);
    await page.mouse.wheel(0, -50);
    await bouton(page, "Aller en bas").click();
    await finDuTour(page);
    await expect(bouton(page, "Détail du tour")).toBeAttached();
    await expect.poll(async () => (await mesurerVue(page)).reste, VITE).toBeLessThan(48);
  });

  test("la molette dans une fenêtre ou un menu ne défile pas la conversation derrière", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([lignes(60)]);
    await page.setViewportSize({ width: 1280, height: 480 });
    await ouvrirProjet(page, await client.exemple("Molette dans une fenêtre"));
    await poster(page, "déroule");
    await finDuTour(page);
    await bouton(page, "Détail du tour").click();
    const boite = page.getByRole("dialog", { name: "Détail du tour" });
    const defile = () => boite.evaluate((e) => e.scrollTop);
    const { haut } = await mesurerVue(page);
    expect(haut).toBeGreaterThan(300);

    // Le fil est en bas : seul un geste vers le haut peut le déplacer.
    await boite.hover();
    await page.mouse.wheel(0, 90);
    await expect.poll(defile).toBeGreaterThan(60);
    await page.mouse.wheel(0, -60);
    await expect.poll(defile).toBeLessThan(60);
    expect((await mesurerVue(page)).haut).toBe(haut);
    await page.keyboard.press("Escape");
    await expect(boite).toHaveCount(0);

    await page.getByRole("button", { name: /Faux modèle/ }).click();
    const choix = page.getByRole("dialog");
    await choix.hover();
    await page.mouse.wheel(0, -60);
    await page.keyboard.press("Escape");
    await expect(choix).toHaveCount(0);
    expect((await mesurerVue(page)).haut).toBe(haut);

    // Hors du fil, mais dans sa colonne : la molette le défile toujours.
    await page.getByRole("heading", { level: 1 }).hover();
    await page.mouse.wheel(0, -60);
    await expect.poll(async () => (await mesurerVue(page)).haut).toBe(haut - 60);
  });
});

test.describe("agent injoignable", () => {
  test.use({ erreursAttendues: [/ERR_CONNECTION_REFUSED/] });

  test("« Réessayer » envoie le message que l'agent n'a jamais reçu", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Agent injoignable"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await page.route(toutLAgent(bac), (route) => route.abort("connectionrefused"));
    await poster(page, "Donne les ventes par ville");
    await expect(page.locator("form").getByRole("alert")).toContainText("ne répond pas");
    await page.unroute(toutLAgent(bac));
    const avant = bac.modele.requetes().length;
    await page.locator("form").getByRole("button", { name: "Réessayer" }).click();
    await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
    expect(demandesRecues(bac)).toEqual(["Bonjour", "Donne les ventes par ville"]);
  });

  test("« Modifier » un message que l'agent n'a jamais reçu garde l'échange d'avant", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Modifier un message perdu"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await page.route(toutLAgent(bac), (route) => route.abort("connectionrefused"));
    await poster(page, "Bonjour, message perdu");
    await expect(page.locator("form").getByRole("alert")).toContainText("ne répond pas");
    await page.unroute(toutLAgent(bac));
    await bouton(page, "Modifier ce message").last().click();
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    expect(demandesRecues(bac)).toEqual(["Bonjour", "Donne les ventes par ville"]);
    await expect(bulle(page, "Bonjour, message perdu")).toHaveCount(0);
    await expect(bulle(page, "Bonjour")).toBeVisible();
  });

  /** Un message jamais reçu, puis `suivant` : les deux partent dans la même entrée. */
  async function envoyerAvecUnPerdu(page: Page, bac: Bac, suivant: string, reponse: string) {
    await page.route(toutLAgent(bac), (route) => route.abort("connectionrefused"));
    await poster(page, "Retiens que je parle de Lyon");
    await expect(page.locator("form").getByRole("alert")).toContainText("ne répond pas");
    await page.unroute(toutLAgent(bac));
    await envoyer(page, suivant, reponse);
    expect(demandesRecues(bac)).toEqual(["Bonjour", "Retiens que je parle de Lyon", suivant]);
  }

  test("modifier un message garde celui qui était reparti avec lui", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Deux messages d'un envoi"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await envoyerAvecUnPerdu(page, bac, "Bonjour encore", "Que veux-tu regarder");
    await bouton(page, "Modifier ce message").last().click();
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    expect(demandesRecues(bac)).toEqual([
      "Bonjour",
      "Retiens que je parle de Lyon",
      "Donne les ventes par ville",
    ]);
    await page.reload();
    await expect(bulle(page, "Donne les ventes par ville")).toBeVisible();
    await expect(bulle(page, "Retiens que je parle de Lyon")).toBeVisible();
  });

  test("la suite « Réessayer » garde le message reparti avec la question", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Deux messages et un refus"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await envoyerAvecUnPerdu(page, bac, "Lis le fichier interdit", "Cette lecture est refusée.");
    const avant = bac.modele.requetes().length;
    await messages(page).getByRole("button", { name: "Réessayer" }).click();
    await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant + 1);
    await finDuTour(page);
    expect(demandesRecues(bac)).toEqual([
      "Bonjour",
      "Retiens que je parle de Lyon",
      "Lis le fichier interdit",
    ]);
  });

  test("un modèle choisi vaut encore pour « Réessayer » après une panne", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Modèle choisi et panne"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    const modele = bouton(page, /^Modèle : /);
    await modele.click();
    await page.getByRole("option", { name: "Faux modèle bis", exact: true }).click();
    await bouton(page, "Changer de modèle").click();
    await page.route(toutLAgent(bac), (route) => route.abort("connectionrefused"));
    await poster(page, "Donne les ventes par ville");
    await expect(page.locator("form").getByRole("alert")).toContainText("ne répond pas");
    await expect.soft(modele).toHaveAccessibleName(/^Modèle : Faux modèle bis/, VITE);
    await page.unroute(toutLAgent(bac));
    await page.locator("form").getByRole("button", { name: "Réessayer" }).click();
    await expect(messages(page).getByText("Lyon vend pour")).toBeVisible();
    expect(bac.modele.requetes().at(-1)!.modele).toBe("scenario-bis");
  });

  test.describe("modification que l'agent n'a jamais reçue", () => {
    const ENVOIS = /\/threads\/[^/]+\/(commands|runs|stream)/;
    const annuler = (page: Page) => page.getByRole("button", { name: "Annuler", exact: true });

    /** Deux échanges, puis « Bonjour un » modifié pendant que l'agent ne répond pas. */
    async function modifierSansAgent(page: Page, projet: string) {
      await ouvrirProjet(page, projet);
      await envoyer(page, "Bonjour un", "Que veux-tu regarder");
      await envoyer(page, "Bonjour deux", "Que veux-tu regarder");
      await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(2);
      await page.route(ENVOIS, (route) => route.abort("connectionrefused"));
      await bouton(page, "Modifier ce message").first().click();
      await poster(page, "Bonjour un corrigé");
      await expect(page.locator("form").getByRole("alert")).toContainText("ne répond pas");
      await page.unroute(ENVOIS);
    }

    test("elle est rouverte avec son texte, et repart d'avant le message", async ({
      page,
      client,
      bac,
    }) => {
      await modifierSansAgent(page, await client.exemple("Modification rouverte"));
      await expect(annuler(page)).toBeVisible();
      await expect(saisie(page)).toHaveValue("Bonjour un corrigé");
      await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
      expect(demandesRecues(bac)).toEqual(["Donne les ventes par ville"]);
      await expect(messages(page).getByText("Bonjour")).toHaveCount(0);
    });

    test("« Modifier » sur sa bulle repart aussi d'avant le message", async ({
      page,
      client,
      bac,
    }) => {
      await modifierSansAgent(page, await client.exemple("Modification modifiée"));
      await bouton(page, "Modifier ce message").last().click();
      await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
      expect(demandesRecues(bac)).toEqual(["Donne les ventes par ville"]);
      await page.reload();
      await expect(messages(page).getByText("Lyon vend pour")).toBeVisible();
      await expect(messages(page).getByText("Bonjour")).toHaveCount(0);
    });

    test("« Réessayer » l'envoie et ferme la modification", async ({ page, client, bac }) => {
      await modifierSansAgent(page, await client.exemple("Modification réessayée"));
      const avant = bac.modele.requetes().length;
      await page.locator("form").getByRole("button", { name: "Réessayer" }).click();
      await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
      await finDuTour(page);
      expect(demandesRecues(bac)).toEqual(["Bonjour un corrigé"]);
      await expect(annuler(page)).toHaveCount(0);
      await expect(saisie(page)).toHaveValue("");
    });

    test("« Envoyer la file » l'emporte avec elle et ferme la modification", async ({
      page,
      client,
      bac,
    }) => {
      await ouvrirProjet(page, await client.exemple("Modification et file"));
      await envoyer(page, "Bonjour un", "Que veux-tu regarder");
      await envoyer(page, "Bonjour deux", "Que veux-tu regarder");
      let couper = () => {};
      const attente = new Promise<void>((suite) => (couper = suite));
      await page.route(ENVOIS, async (route) => {
        await attente;
        await route.abort("connectionrefused");
      });
      await bouton(page, "Modifier ce message").first().click();
      await poster(page, "Bonjour un corrigé");
      await poster(page, "Donne les ventes par ville");
      await expect(enAttente(page).getByText("Donne les ventes par ville")).toBeVisible();
      couper();
      await expect(annuler(page)).toBeVisible();
      await page.unroute(ENVOIS);
      await bouton(page, "Envoyer la file").click();
      await expect(messages(page).getByText("Lyon vend pour")).toBeVisible();
      expect(demandesRecues(bac)).toEqual(["Bonjour un corrigé", "Donne les ventes par ville"]);
      await expect(annuler(page)).toHaveCount(0);
      await expect(saisie(page)).toHaveValue("");
    });

    for (const geste of ["Réessayer", "Annuler"]) {
      test(`« ${geste} » garde à l'écran, et pour la suite, le message reparti avec elle`, async ({
        page,
        client,
        bac,
      }) => {
        await ouvrirProjet(page, await client.exemple(`Voisin gardé, ${geste}`));
        await envoyer(page, "Bonjour", "Que veux-tu regarder");
        await envoyerAvecUnPerdu(page, bac, "Bonjour encore", "Que veux-tu regarder");
        await page.route(ENVOIS, (route) => route.abort("connectionrefused"));
        await bouton(page, "Modifier ce message").last().click();
        await poster(page, "Bonjour corrigé");
        await expect(annuler(page)).toBeVisible();
        await page.unroute(ENVOIS);
        const avant = bac.modele.requetes().length;
        if (geste === "Annuler") await annuler(page).click();
        else {
          await page.locator("form").getByRole("button", { name: geste }).click();
          await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
          await finDuTour(page);
        }
        await expect(annuler(page)).toHaveCount(0);
        await expect(bulle(page, "Retiens que je parle de Lyon")).toBeVisible();
        await bouton(page, "Modifier ce message").last().click();
        await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
        expect(demandesRecues(bac)).toEqual([
          "Bonjour",
          "Retiens que je parle de Lyon",
          "Donne les ventes par ville",
        ]);
      });
    }

    test("« Annuler » y renonce : le fil et le message suivant n'en gardent rien", async ({
      page,
      client,
      bac,
    }) => {
      await modifierSansAgent(page, await client.exemple("Modification abandonnée"));
      await annuler(page).click();
      await expect(bulle(page, "Bonjour un corrigé")).toHaveCount(0);
      await expect(saisie(page)).toHaveValue("");
      await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
      expect(demandesRecues(bac)).toEqual([
        "Bonjour un",
        "Bonjour deux",
        "Donne les ventes par ville",
      ]);
    });
  });
});

test.describe("lecture du fil en panne", () => {
  test.use({ erreursAttendues: [/status of (403|500)/] });
  const refuser = (statut: number) => ({
    status: statut,
    headers: { "access-control-allow-origin": "*" },
  });

  test("« Réessayer » relit le fil, sans relancer un tour déjà fini", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Fil à relire"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    const avant = bac.modele.requetes().length;
    const lectures = /\/threads\/[^/]+\/(state|stream)/;
    await page.route(lectures, (route) => route.fulfill(refuser(403)));
    await page.reload();
    const alerte = page.locator("form").getByRole("alert");
    await expect(alerte).toBeVisible();
    await expect(bulle(page, "Bonjour")).toHaveCount(0);
    await page.unroute(lectures);
    await page.locator("form").getByRole("button", { name: "Réessayer" }).click();
    await expect(bulle(page, "Bonjour")).toBeVisible();
    await expect(alerte).toHaveCount(0);
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(1);
    expect(bac.modele.requetes()).toHaveLength(avant);
  });

  test("l'historique illisible rouvre la modification et garde le brouillon tapé entre-temps", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Historique illisible"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    let repondre = () => {};
    const attente = new Promise<void>((suite) => (repondre = suite));
    await page.route(/\/threads\/[^/]+\/history/, async (route) => {
      await attente;
      await route.fulfill(refuser(403));
    });
    await bouton(page, "Modifier ce message").click();
    await poster(page, "Bonjour corrigé");
    await expect(saisie(page)).toHaveValue("");
    await saisie(page).fill("Un brouillon tapé pendant l'attente");
    repondre();
    await expect(page.locator("form").getByRole("alert")).toBeVisible();
    await expect(saisie(page)).toHaveValue("Bonjour corrigé");
    await page.getByRole("button", { name: "Annuler", exact: true }).click();
    await expect(saisie(page)).toHaveValue("Un brouillon tapé pendant l'attente");
  });
});

test.describe("preuves, certification et avis", () => {
  test("un nombre inventé est signalé, un nombre prouvé ouvre sa cellule", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Nombres prouvés"));
    await envoyer(page, "Dis un chiffre inventé", "un record.");
    await messages(page)
      .getByText(/^777.777$/)
      .focus();
    await expect(page.getByRole("tooltip")).toContainText("ne vient d'aucune analyse");
    await expect(messages(page).getByText("1 nombre non retrouvé")).toBeVisible();

    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    await page.reload();
    const prouve = bouton(page, /Voir la preuve de 246.150/);
    await prouve.click();
    const boite = page.getByRole("dialog", { name: /Preuve du nombre/ });
    await expect(boite).toContainText("Nantes");
    await expect(boite.getByText("246150", { exact: true }).first()).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(boite).toHaveCount(0);
    await expect(prouve).toBeFocused();
  });

  test("questions et suites remplissent la saisie sans partir ; « Certifier » écrit la requête", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Questions de départ");
    const [question] = await client.lire<{ texte: string }[]>("suggerer", { projet });
    await ouvrirProjet(page, projet);
    const avant = bac.modele.requetes().length;
    await bouton(page, question!.texte).click();
    await expect(saisie(page)).toHaveValue(question!.texte);
    await expect(saisie(page)).toBeFocused();

    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    const apres = bac.modele.requetes().length;
    expect(apres - avant).toBe(2);
    await bouton(page, "En faire un support").click();
    await expect(saisie(page)).toHaveValue("Fais-en un support.");
    expect(bac.modele.requetes()).toHaveLength(apres);

    await bouton(page, "Certifier l'analyse ca-par-ville").click();
    const boite = page.getByRole("dialog", { name: "Certifier cette analyse" });
    await boite.getByRole("textbox").fill("Combien vend chaque ville ?");
    await boite.getByRole("button", { name: "Certifier", exact: true }).click();
    await expect(messages(page).getByText("Certifiée", { exact: true })).toBeVisible();
    const requete = await client.fichier(projet, "requetes", "ca-par-ville.json");
    expect(requete).toContain("Combien vend chaque ville ?");
  });

  test("l'étape propose la question posée, et garde l'insigne après un rechargement", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Insigne certifiée");
    await ouvrirProjet(page, projet);
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    await bouton(page, "Certifier l'analyse ca-par-ville").click();
    const champ = page.getByRole("dialog").getByRole("textbox");
    await expect.soft(champ).toHaveValue("Donne les ventes par ville", VITE);
    await page.keyboard.press("Escape");
    await client.action("certifier_requete", {
      projet,
      analyse: "ca-par-ville",
      question: "Combien vend chaque ville ?",
    });
    await page.reload();
    await expect(messages(page).getByText("Lyon vend pour")).toBeVisible();
    await expect(messages(page).getByText("Certifiée", { exact: true })).toBeVisible(VITE);
  });

  test("un avis négatif exige un motif, puis s'écrit dans le journal du projet", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Avis négatif");
    await ouvrirProjet(page, projet);
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await bouton(page, "Avis négatif sur cette réponse").click();
    const motif = page.getByRole("textbox", { name: "Qu'est-ce qui ne va pas ?" });
    await expect(motif).toBeFocused();
    const envoi = messages(page).getByRole("button", { name: "Envoyer" });
    await envoi.click();
    await expect(page.getByRole("alert")).toHaveText("Indique un motif pour cet avis.");
    await motif.fill("Trop vague, à préciser");
    await envoi.click();
    await expect(messages(page).getByText("Avis enregistré")).toBeVisible();

    const avis = (await client.fichier(projet, "journal.jsonl"))
      .trim()
      .split("\n")
      .map((ligne) => JSON.parse(ligne) as { type: string; details: Record<string, unknown> })
      .filter((ligne) => ligne.type === "avis")
      .map((ligne) => ligne.details);
    expect(avis).toHaveLength(1);
    expect(avis[0]).toMatchObject({
      avis: "bas",
      cible: "reponse",
      motif: "Trop vague, à préciser",
    });
  });
});
