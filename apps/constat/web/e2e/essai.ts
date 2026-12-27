// Fixtures des essais de bout en bout (spec 103). Un essai importe `test` et `expect` d'ici.
import { type Page, expect, test as base } from "@playwright/test";
import { ClientBac } from "./bac/client.ts";
import { type Bac, demarrerBac } from "./bac/pile.ts";

export { expect };

interface FixturesProcessus {
  bac: Bac;
  /** L'agent sans l'interface : préparer un projet, vérifier un effet. */
  client: ClientBac;
}
interface FixturesEssai {
  /** Erreurs de console attendues par cet essai (une panne jouée exprès). */
  erreursAttendues: RegExp[];
}

/**
 * Toute requête à l'agent du bac, à donner à `page.route` pour le rendre injoignable : les lectures par
 * son adresse, les flux par le sous-nom de `localhost` propre à l'onglet (`src/lib/flux.ts`).
 */
export const toutLAgent = (bac: Bac) =>
  new RegExp(`^http://(127\\.0\\.0\\.1|onglet-\\w+\\.localhost):${new URL(bac.agent).port}/`);

export const test = base.extend<FixturesEssai, FixturesProcessus>({
  bac: [
    async ({}, use) => {
      const bac = await demarrerBac();
      await use(bac);
      await bac.arreter();
    },
    { scope: "worker", timeout: 150_000 },
  ],
  client: [async ({ bac }, use) => use(new ClientBac(bac)), { scope: "worker" }],
  baseURL: async ({ bac }, use) => use(bac.web),
  erreursAttendues: [[], { option: true }],
  // Un essai échoue sur une erreur de console ou une requête hors du bac, même si ses
  // vérifications passent.
  page: async ({ page, bac, erreursAttendues }, use) => {
    const defauts: string[] = [];
    const duBac = (url: string) => url.startsWith(`${bac.web}/`) || toutLAgent(bac).test(url);
    page.on("request", (requete) => {
      const url = requete.url();
      if (/^https?:/.test(url) && !duBac(url)) defauts.push(`requête hors du bac : ${url}`);
    });
    page.on("pageerror", (erreur) => defauts.push(`exception : ${erreur.message}`));
    page.on("console", (message) => {
      if (message.type() !== "error") return;
      const texte = `${message.text()} (${message.location().url})`;
      if (!erreursAttendues.some((motif) => motif.test(texte))) defauts.push(`console : ${texte}`);
    });
    await use(page);
    bac.modele.retirerAjouts();
    expect(defauts, "console et réseau").toEqual([]);
  },
});

const CLE_ETAT = "constat:interface:v1"; // `src/lib/etatInterface.ts`

/** Ouvre l'interface sur un projet, comme au retour de l'utilisateur sur son dernier projet. */
export async function ouvrirProjet(page: Page, projet: string) {
  await page.goto("/");
  await page.evaluate(
    ([cle, dernierProjet]) => {
      const etat = JSON.parse(localStorage.getItem(cle!) ?? "{}") as object;
      localStorage.setItem(cle!, JSON.stringify({ version: 1, ...etat, dernierProjet }));
    },
    [CLE_ETAT, projet],
  );
  await page.reload();
  await expect(saisie(page)).toBeVisible();
}

export const saisie = (page: Page) => page.getByRole("combobox", { name: "Message" });

export const messages = (page: Page) => page.getByRole("list", { name: "Messages", exact: true });

/** Envoie un message, attend sa réponse (texte joué par le scénario), puis la fin du tour. */
export async function envoyer(page: Page, texte: string, reponse: string | RegExp) {
  await saisie(page).fill(texte);
  await saisie(page).press("Enter");
  await expect(messages(page).getByText(reponse).last()).toBeVisible();
  await expect(page.getByRole("button", { name: "Arrêter" })).toHaveCount(0);
}

/** Dépose des fichiers dans l'app, comme un glisser depuis le bureau. */
export async function deposer(page: Page, fichiers: { nom: string; contenu: string }[]) {
  const transfert = await page.evaluateHandle((liste) => {
    const donnees = new DataTransfer();
    for (const { nom, contenu } of liste) donnees.items.add(new File([contenu], nom));
    return donnees;
  }, fichiers);
  for (const type of ["dragenter", "dragover", "drop"])
    await page.dispatchEvent("body", type, { dataTransfer: transfert });
}
