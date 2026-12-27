// Spec 104 : ce que l'utilisateur attend, à vide et pendant un tour de l'agent.
import { expect, ouvrirProjet, saisie, test } from "./essai.ts";

interface Fiche {
  id: string;
  archive?: boolean;
}

test("pendant un tour, archiver un projet et en ouvrir un autre n'attendent pas sa fin", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([
    { quand: "prends ton temps", etapes: [{ attente: 6_000, texte: "Fin du tour lent." }] },
  ]);
  const projet = await client.exemple("Tour en cours ailleurs");
  const range = await client.exemple("Projet à ranger");
  const vise = await client.exemple("Projet à ouvrir");
  await ouvrirProjet(page, projet);
  const avant = bac.modele.requetes().length;
  await saisie(page).fill("Prends ton temps");
  await saisie(page).press("Enter");
  await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);

  await page.getByRole("button", { name: "Projets", exact: true }).click();
  await page.locator(`[data-ligne="${range}"]`).click({ button: "right" });
  await page.getByRole("menuitem", { name: "Archiver" }).click();
  await expect
    .poll(
      async () =>
        (await client.lire<Fiche[]>("lister", { inclure_archives: true })).find(
          (p) => p.id === range,
        )?.archive,
      { timeout: 1_500 },
    )
    .toBe(true);

  await page.locator(`[data-ligne="${vise}"]`).click();
  await expect(page.getByRole("button", { name: /^ventes\.csv/ })).toBeVisible({ timeout: 1_500 });
  await expect(page.getByRole("heading", { name: "Projet à ouvrir", level: 1 })).toBeVisible();
});

test("à vide, une écriture ne connaît plus le temps mort de la file", async ({ client }) => {
  // La file dormait 500 ms entre deux regards : une écriture en prenait 833 en médiane.
  const projet = await client.exemple("Sans temps mort");
  const durees: number[] = [];
  for (let i = 0; i < 9; i++) {
    const debut = performance.now();
    await client.action("definir_memoire", { projet, texte: `Note ${i}` });
    durees.push(performance.now() - debut);
  }
  durees.sort((a, b) => a - b);
  expect(durees[4]).toBeLessThan(300);
  expect(await client.fichier(projet, "memoire.md")).toContain("Note 8");
});
