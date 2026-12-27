// Spec 106 : la sensation de fluidité, vérifiée par des mesures dans la page (images, positions,
// origine d'une animation), pas par des captures.
import type { Page } from "@playwright/test";
import { envoyer, expect, messages, ouvrirProjet, saisie, test } from "./essai.ts";

const support = (page: Page) => page.getByRole("complementary", { name: "Support" });
const VERSIONS = { titre: "Ventes des boutiques" };

/** Compte, image par image, celles où aucun élément du sélecteur n'est à l'écran (avec ce texte). */
async function surveiller(page: Page, selecteur: string, texte = "") {
  await page.evaluate(
    ([selecteur, texte]) => {
      const releve = { fautes: 0, images: 0 };
      (window as unknown as { releve: typeof releve }).releve = releve;
      const image = () => {
        releve.images++;
        const vus = [...document.querySelectorAll(selecteur!)];
        if (!vus.some((e) => `${e.textContent} ${e.ariaLabel}`.includes(texte!))) releve.fautes++;
        requestAnimationFrame(image);
      };
      requestAnimationFrame(image);
    },
    [selecteur, texte],
  );
}
const releve = (page: Page) =>
  page.evaluate(() => (window as unknown as { releve: { fautes: number; images: number } }).releve);

test("changer de version garde une diapositive à l'écran", async ({ page, client }) => {
  const projet = await client.exemple("Versions sans vide");
  await client.demander(projet, "Fais un support");
  await client.demander(projet, "Fais un support");
  await ouvrirProjet(page, projet);
  await page.getByRole("button", { name: /^Supports/ }).click();
  await page.getByRole("button", { name: new RegExp(`^${VERSIONS.titre}`) }).click();
  await expect(
    support(page).getByRole("button", { name: "Diapositive 1", exact: true }),
  ).toBeVisible();

  await surveiller(page, 'aside[aria-label="Support"] [aria-label="Diapositive 1"]');
  await support(page)
    .getByRole("button", { name: /^Version du support/ })
    .click();
  await page.getByRole("menuitem", { name: /^v1/ }).click();
  await expect(
    support(page).getByRole("button", { name: /^Version du support : .*v1/ }),
  ).toBeVisible();
  const { fautes, images } = await releve(page);
  expect(images).toBeGreaterThan(5);
  expect(fautes).toBe(0);
});

test("le sélecteur de modèle ne disparaît pas quand on ouvre une autre conversation", async ({
  page,
  client,
}) => {
  const projet = await client.exemple("Sélecteur stable");
  await client.demander(projet, "Bonjour");
  await ouvrirProjet(page, projet);
  const modele = page.getByRole("button", { name: /Faux modèle/ });
  await expect(modele).toBeVisible();
  // Ce que l'œil voit des deux sélecteurs, image par image : nom, place, largeur, opacité. Tout changement
  // (nom effacé, voisin poussé, bouton grisé) ajoute un aspect.
  await page.evaluate(() => {
    const aspects = { images: 0, vus: new Set<string>() };
    (window as unknown as { aspects: typeof aspects }).aspects = aspects;
    const aspect = (debut: string) => {
      const bouton = document.querySelector(`button[aria-label^="${debut} : "]`);
      const nom = bouton?.querySelector("span.truncate");
      if (!bouton || !nom) return `${debut} absent`;
      const { left, width } = bouton.getBoundingClientRect();
      const opacites = [bouton, nom].map((e) => getComputedStyle(e).opacity);
      return `${nom.textContent} ${Math.round(left)}+${Math.round(width)} ${opacites.join("/")}`;
    };
    const image = () => {
      aspects.images++;
      aspects.vus.add(`${aspect("Modèle")} | ${aspect("Réflexion")}`);
      requestAnimationFrame(image);
    };
    requestAnimationFrame(image);
  });
  await page.getByRole("list", { name: "Conversations" }).getByText("Sans titre").click();
  await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
  await expect(modele).toBeVisible();
  // Une conversation s'ouvre parfois en moins de cinq images : la mesure continue un peu après.
  const vus = await page.waitForFunction(() => {
    const { aspects } = window as unknown as { aspects: { images: number; vus: Set<string> } };
    return aspects.images > 5 && [...aspects.vus];
  });
  const aspects = (await vus.jsonValue()) as string[];
  expect(aspects).toHaveLength(1);
  expect(aspects[0]).toMatch(/^Faux modèle .* \| Auto /);
});

test("un menu s'ouvre depuis son bouton, pas depuis son centre", async ({ page, client }) => {
  const projet = await client.exemple("Origine du menu");
  await ouvrirProjet(page, projet);
  await page.evaluate(() => {
    const origines: string[] = [];
    (window as unknown as { origines: string[] }).origines = origines;
    new MutationObserver(() => {
      const menu = document.querySelector('[role="menu"]');
      if (!menu) return;
      const lire = () => origines.push(getComputedStyle(menu).transformOrigin);
      lire();
      for (let i = 1; i <= 6; i++) setTimeout(lire, i * 25);
    }).observe(document.body, { childList: true, subtree: true });
  });
  await page.getByRole("button", { name: "Actions pour la source « ventes.csv »" }).click();
  await expect(page.getByRole("menu")).toBeVisible();
  await expect
    .poll(() => page.evaluate(() => (window as unknown as { origines: string[] }).origines.length))
    .toBeGreaterThan(4);
  const origines = await page.evaluate(
    () => (window as unknown as { origines: string[] }).origines,
  );
  // La première lecture précède la mise en place par Radix ; ensuite, l'origine ne bouge plus.
  expect(new Set(origines.slice(1)).size).toBe(1);
});

test.describe("fenêtre étroite", () => {
  test.use({ viewport: { width: 760, height: 800 } });

  test("choisir une conversation replie la barre et rend la main à la saisie", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Barre qui se replie");
    await client.demander(projet, "Bonjour");
    await ouvrirProjet(page, projet);
    await page.getByRole("button", { name: "Ouvrir la barre du projet" }).click();
    const barre = page.getByRole("dialog", { name: "Barre du projet" });
    await barre.getByRole("list", { name: "Conversations" }).getByText("Sans titre").click();
    await expect(barre).toHaveCount(0);
    await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
    await expect(saisie(page)).toBeFocused();
  });

  test("cliquer hors de la barre la ferme, même avec un support ouvert", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Voile au-dessus");
    await ouvrirProjet(page, projet);
    await envoyer(page, "Fais un support", "Lyon porte les ventes");
    await expect(support(page)).toBeVisible();
    await page.keyboard.press("ControlOrMeta+\\");
    const barre = page.getByRole("dialog", { name: "Barre du projet" });
    await expect(barre).toBeVisible();
    await page.mouse.click(700, 500);
    await expect(barre).toHaveCount(0);
    await expect(support(page)).toBeVisible();
  });
});

test("le fil n'est jamais muet pendant un tour", async ({ page, client, bac }) => {
  const requete = {
    nom: "interroger",
    args: { sql: "SELECT count(*) AS n FROM ventes", id: "lignes", description: "Lignes" },
  };
  bac.modele.ajouter([
    {
      quand: "prends ton temps",
      etapes: [
        { vide: 1_500, texte: "Je compte.", outils: [requete] },
        { attente: 1_800, texte: "Voilà le compte." },
      ],
    },
  ]);
  await ouvrirProjet(page, await client.exemple("Silences"));
  await saisie(page).fill("Prends ton temps");
  await saisie(page).press("Enter");
  const reflechit = messages(page).getByText(/^L'agent réfléchit/);
  // Premier morceau vide : l'attente reste dite jusqu'au premier mot.
  await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(0);
  await page.waitForTimeout(900); // au milieu du silence : c'est l'instant qu'on mesure
  await expect(reflechit).toBeVisible({ timeout: 100 });
  await expect(messages(page).getByText("Je compte.")).toBeVisible();
  // Entre l'outil fini et la réponse.
  await expect(reflechit).toBeVisible({ timeout: 1_500 });
  await expect(messages(page).getByText("Voilà le compte.")).toBeVisible();
  await expect(reflechit).toHaveCount(0);
});

test("taper un message ne déplace pas la réponse qu'on lit", async ({ page, client, bac }) => {
  const requete = {
    nom: "interroger",
    args: { sql: "SELECT count(*) AS n FROM ventes", id: "lignes", description: "Lignes" },
  };
  // Une réponse plus haute que la vue, lue jusqu'à sa dernière ligne.
  const longue = Array.from({ length: 40 }, (_, i) => `Constat ${i + 1}, sans chiffre.`);
  bac.modele.ajouter([
    {
      quand: "détaille",
      etapes: [{ outils: [requete] }, { texte: `${longue.join("\n\n")}\n\nDernière ligne lue.` }],
    },
  ]);
  const projet = await client.exemple("Réponse immobile");
  await client.demander(projet, "Détaille les ventes");
  await ouvrirProjet(page, projet);
  await page.getByRole("list", { name: "Conversations" }).getByText("Sans titre").click();
  await expect(page.getByRole("list", { name: "Suites possibles" })).toBeVisible();
  await messages(page).evaluate((liste) => {
    liste.parentElement!.scrollTop = liste.parentElement!.scrollHeight;
  });
  const reponse = messages(page).getByText("Dernière ligne lue.");
  const avant = (await reponse.boundingBox())!.y;
  await saisie(page).pressSequentially("Et");
  await expect(page.getByRole("list", { name: "Suites possibles" })).toHaveCount(0);
  expect((await reponse.boundingBox())!.y).toBe(avant);
});

test("une réponse qui s'écrit sous la vue propose d'aller en bas", async ({ page, client }) => {
  await ouvrirProjet(page, await client.exemple("Réponse sous la vue"));
  await saisie(page).fill("Une réponse longue");
  await saisie(page).press("Enter");
  const allerEnBas = page.getByRole("button", { name: "Aller en bas" });
  await expect(messages(page).getByText("Paragraphe 1 ")).toBeVisible();
  await expect(allerEnBas).toHaveCount(0);
  await expect(allerEnBas).toBeVisible({ timeout: 15_000 });
  await allerEnBas.click();
  await expect(allerEnBas).toHaveCount(0);
  await page.getByRole("button", { name: "Arrêter" }).click();
});

test("les lignes d'une section ne bougent pas pendant qu'elle s'ouvre", async ({
  page,
  client,
}) => {
  const projet = await client.exemple("Section qui s'ouvre");
  await client.demander(projet, "Fais un support");
  await ouvrirProjet(page, projet);
  const section = page.getByRole("button", { name: /^Supports/ });
  await expect(section).toBeVisible();
  // Le focus sur une ligne encore masquée : le conteneur défilait pour la montrer, puis revenait.
  const places = await section.evaluate(async (bouton: HTMLElement) => {
    const image = () => new Promise((suite) => requestAnimationFrame(suite));
    bouton.click();
    const vues = new Set<number>();
    for (let i = 0; i < 25; i++) {
      await image();
      const ligne = document.querySelector<HTMLElement>('ul[aria-label="Supports"] [data-ligne]');
      if (!ligne) continue;
      ligne.focus();
      vues.add(Math.round(ligne.getBoundingClientRect().top));
    }
    return [...vues];
  });
  expect(places).toHaveLength(1);
});

test("fermer un support rend le focus à sa ligne", async ({ page, client }) => {
  const projet = await client.exemple("Focus après fermeture");
  await client.demander(projet, "Fais un support");
  await ouvrirProjet(page, projet);
  await page.getByRole("button", { name: /^Supports/ }).click();
  const ligne = page.getByRole("button", { name: new RegExp(`^${VERSIONS.titre}`) });
  await ligne.click();
  await support(page).getByRole("button", { name: "Fermer le support" }).click();
  await expect(support(page)).toHaveCount(0);
  await expect(ligne).toBeFocused();
});
