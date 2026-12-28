// Une analyse calculée dans une conversation, relue et affichée dans une autre (spec 115).
import type { Scenario } from "./bac/fauxModele.ts";
import { envoyer, expect, messages, ouvrirProjet, test } from "./essai.ts";

const TITRE = "Chiffre d'affaires par ville, en euros";
const CALCULER: Scenario = {
  quand: "calcule les villes",
  etapes: [
    {
      outils: [
        {
          nom: "interroger",
          args: {
            id: "ca-par-ville",
            sql: "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville ORDER BY ca DESC",
            description: TITRE,
          },
        },
      ],
    },
    { texte: "Calcul terminé." },
  ],
};
const RELIRE: Scenario = {
  quand: "quelle ville vend le plus",
  etapes: [
    // Le réflexe d'avant la spec : l'analyse prise pour une table.
    {
      outils: [
        {
          nom: "interroger",
          args: { id: "lecture", sql: 'SELECT * FROM "ca-par-ville"', description: "Lecture" },
        },
      ],
    },
    { outils: [{ nom: "relire", args: { analyse: "ca-par-ville" } }] },
    { outils: [{ nom: "afficher", args: { analyse: "ca-par-ville", forme: "barres" } }] },
    { texte: "Voici le classement." },
  ],
};

test("une autre conversation relit l'analyse et l'affiche, sans refaire la requête", async ({
  page,
  client,
  bac,
}) => {
  bac.modele.ajouter([CALCULER, RELIRE]);
  await ouvrirProjet(page, await client.exemple("Relire une analyse"));
  await envoyer(page, "calcule les villes", "Calcul terminé.");
  await page
    .getByRole("complementary", { name: "Projet" })
    .getByRole("button", { name: "Nouvelle conversation" })
    .click();
  await expect(messages(page).getByText("Calcul terminé.")).toHaveCount(0);

  await envoyer(page, "quelle ville vend le plus ?", "Voici le classement.");

  await expect(messages(page).getByRole("figure", { name: TITRE })).toBeVisible();
  const etape = messages(page)
    .getByRole("listitem")
    .filter({ hasText: "Analyse relue : ca-par-ville" });
  await etape.last().getByRole("button", { name: "Voir le résultat" }).click();
  await expect(etape.last().getByRole("table")).toBeVisible();

  // Ce que le modèle a reçu : un refus qui dit quoi faire, puis les valeurs.
  const recu = (bac.modele.requetes().at(-1)?.messages ?? []).map((m) => m.texte).join("\n");
  expect(recu).toContain("Lis son résultat avec relire");
  expect(recu).not.toContain("Did you mean");
  expect(recu).toMatch(/Relue, calculée le \d{4}-\d{2}-\d{2}\. Chiffre d'affaires par ville/);
  // Le refus est suivi d'une relecture : il ne reste pas en erreur.
  await expect(messages(page).getByText("corrigé ensuite")).toBeVisible();
});
