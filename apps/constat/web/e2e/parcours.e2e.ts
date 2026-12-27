import { envoyer, expect, messages, ouvrirProjet, saisie, test } from "./essai.ts";

test.describe("parcours complet", () => {
  test("de l'exemple au support publié, retrouvé après un rechargement", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Essayer avec un exemple" }).click();
    await expect(saisie(page)).toBeVisible();

    await envoyer(page, "Fais un support des ventes", "Lyon porte les ventes, avec 362 730 €");
    const support = page.getByRole("complementary", { name: "Support" });
    await expect(support.getByText("Ventes des boutiques").first()).toBeVisible();

    await page.reload();
    await expect(messages(page).getByText("Fais un support des ventes")).toBeVisible();
    await expect(messages(page).getByText("Lyon porte les ventes")).toBeVisible();
  });

  test("une réponse chiffrée vient d'une analyse gardée dans le projet", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Ventes chiffrées");
    await ouvrirProjet(page, projet);
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");

    const analyse = JSON.parse(await client.fichier(projet, "analyses", "ca-par-ville.json")) as {
      sql: string;
    };
    expect(analyse.sql).toContain("GROUP BY ville");
  });
});
