// Ce qui entoure le tour : pièces jointes, mentions, commandes, modèle, réflexion, agent,
// enregistrements et carte de validation, relais, palette.
import { readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { crc32 } from "node:zlib";
import type { Page } from "@playwright/test";
import type { ClientBac } from "./bac/client.ts";
import type { Bac } from "./bac/pile.ts";
import {
  deposer,
  envoyer,
  expect,
  messages,
  ouvrirProjet,
  saisie,
  test,
  toutLAgent,
} from "./essai.ts";

/** Un défaut connu échoue vite : la page est déjà stable quand on vérifie. */
const VITE = { timeout: 1_500 };
const SANS_SCENARIO = "Réponse du faux modèle, sans scénario.";

// --- Repères ----------------------------------------------------------------------------------

const bouton = (page: Page, nom: string | RegExp) => page.getByRole("button", { name: nom });
const barre = (page: Page) => page.getByRole("complementary", { name: "Projet" });
const puces = (page: Page) =>
  page.getByRole("list", { name: "Pièces jointes" }).getByRole("listitem");
const piecesDuFil = (page: Page) =>
  messages(page).getByRole("list", { name: "Pièces du message" }).getByRole("listitem");
const selecteurModele = (page: Page) => bouton(page, /^Modèle : /);
const selecteurAgent = (page: Page) => page.getByRole("combobox", { name: /^Agent : / });
const enregistrer = (page: Page) => page.getByRole("button", { name: "Enregistrer", exact: true });
const neuve = (page: Page) => barre(page).getByRole("button", { name: "Nouvelle conversation" });

const fichier = (name: string, texte: string) => ({
  name,
  mimeType: "text/csv",
  buffer: Buffer.from(texte, "utf8"),
});
const joindre = (page: Page, fichiers: { name: string; mimeType: string; buffer: Buffer }[]) =>
  page.getByLabel("Choisir des fichiers à joindre au message").setInputFiles(fichiers);

async function poster(page: Page, texte: string) {
  await saisie(page).fill(texte);
  await saisie(page).press("Enter");
}

async function choisirModele(page: Page, nom: string) {
  await selecteurModele(page).click();
  await page.getByRole("option", { name: nom, exact: true }).click();
}

/** Ouvre la palette, cherche, attend la ligne et lance la première. */
async function parLaPalette(page: Page, requete: string, ligne: string | RegExp) {
  await page.keyboard.press("ControlOrMeta+k");
  await page.getByRole("combobox", { name: "Rechercher une commande ou un objet" }).fill(requete);
  await expect(page.getByRole("option", { name: ligne }).first()).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await page.keyboard.press("Enter");
}

// --- Ce que le modèle a reçu, ce que l'agent a gardé ---------------------------------------------

const derniere = (bac: Bac) => bac.modele.requetes().at(-1)!;
const texteRecu = (bac: Bac) =>
  derniere(bac)
    .messages.map((m) => m.texte)
    .join("\n");

const tables = async (client: ClientBac, projet: string) =>
  (await client.lire<{ sources: { table: string }[] }>("ouvrir", { projet })).sources.map(
    (s) => s.table,
  );

const document = (client: ClientBac, projet: string, nom: string, texte: string) =>
  client.action<{ id: string }>("ajouter_document", {
    projet,
    nom_fichier: nom,
    contenu_b64: Buffer.from(texte, "utf8").toString("base64"),
  });

/** L'agent ne coche qu'`interroger` ; `relire` (spec 115) et `afficher` (spec 109) le suivent. */
const OUTILS_DU_LECTEUR = ["interroger", "relire", "afficher"];
const agentLecteur = (client: ClientBac, projet: string) =>
  client.action("definir_agent", {
    portee: "projet",
    projet,
    nom: "lecteur",
    description: "Lit les ventes, ne compose rien",
    skill: "bilan",
    outils: ["interroger"],
    modele: "faux:scenario-bis",
  });

/** Lance un tour qui dure `attente` ms et attend que le modèle l'ait reçu : la file est prise. */
async function occuperAgent(page: Page, bac: Bac, attente: number) {
  bac.modele.ajouter([
    { quand: "tour qui dure", etapes: [{ attente, texte: "Fin du tour lent." }] },
  ]);
  const avant = bac.modele.requetes().length;
  await poster(page, "Un tour qui dure");
  await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
}

/** Classeur minimal, une feuille par entrée : archive ZIP sans compression. */
function classeur(feuilles: Record<string, (string | number)[][]>): Buffer {
  const noms = Object.keys(feuilles);
  const xml = (corps: string) => `<?xml version="1.0" encoding="UTF-8"?>${corps}`;
  const base = "http://schemas.openxmlformats.org";
  const cellule = (v: string | number) =>
    typeof v === "number" ? `<c><v>${v}</v></c>` : `<c t="inlineStr"><is><t>${v}</t></is></c>`;
  const parties: [string, string][] = [
    [
      "[Content_Types].xml",
      `<Types xmlns="${base}/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>${noms.map((_, i) => `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join("")}</Types>`,
    ],
    [
      "_rels/.rels",
      `<Relationships xmlns="${base}/package/2006/relationships"><Relationship Id="rId1" Type="${base}/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>`,
    ],
    [
      "xl/workbook.xml",
      `<workbook xmlns="${base}/spreadsheetml/2006/main" xmlns:r="${base}/officeDocument/2006/relationships"><sheets>${noms.map((nom, i) => `<sheet name="${nom}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join("")}</sheets></workbook>`,
    ],
    [
      "xl/_rels/workbook.xml.rels",
      `<Relationships xmlns="${base}/package/2006/relationships">${noms.map((_, i) => `<Relationship Id="rId${i + 1}" Type="${base}/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join("")}</Relationships>`,
    ],
    ...noms.map((nom, i): [string, string] => [
      `xl/worksheets/sheet${i + 1}.xml`,
      `<worksheet xmlns="${base}/spreadsheetml/2006/main"><sheetData>${feuilles[nom]!.map((ligne) => `<row>${ligne.map(cellule).join("")}</row>`).join("")}</sheetData></worksheet>`,
    ]),
  ];
  const locaux: Buffer[] = [];
  const index: Buffer[] = [];
  let position = 0;
  for (const [nom, corps] of parties) {
    const [chemin, contenu] = [Buffer.from(nom), Buffer.from(xml(corps))];
    const commun = Buffer.alloc(26);
    commun.writeUInt16LE(20, 0);
    commun.writeUInt32LE(crc32(contenu), 10);
    commun.writeUInt32LE(contenu.length, 14);
    commun.writeUInt32LE(contenu.length, 18);
    commun.writeUInt16LE(chemin.length, 22);
    const local = Buffer.concat([Buffer.from("PK\x03\x04"), commun, chemin, contenu]);
    const fin = Buffer.alloc(14);
    fin.writeUInt32LE(position, 10);
    index.push(Buffer.concat([Buffer.from("PK\x01\x02\x14\x00"), commun, fin, chemin]));
    locaux.push(local);
    position += local.length;
  }
  const repertoire = Buffer.concat(index);
  const cloture = Buffer.alloc(18);
  cloture.writeUInt16LE(parties.length, 4);
  cloture.writeUInt16LE(parties.length, 6);
  cloture.writeUInt32LE(repertoire.length, 8);
  cloture.writeUInt32LE(position, 12);
  return Buffer.concat([...locaux, repertoire, Buffer.from("PK\x05\x06"), cloture]);
}

// --- Pièces jointes ---------------------------------------------------------------------------

test.describe("pièces jointes", () => {
  test("choisir, coller et lâcher : rien n'est déposé avant l'envoi, l'agent reçoit une référence", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Pièces jointes");
    await ouvrirProjet(page, projet);
    await joindre(page, [fichier("budget.csv", "poste,montant\nLoyer secret,4321\n")]);
    await saisie(page).evaluate((champ) => {
      const donnees = new DataTransfer();
      donnees.items.add(new File(["Porter Lyon à 400 000 euros."], "Objectif été.md"));
      champ.dispatchEvent(
        new ClipboardEvent("paste", { clipboardData: donnees, bubbles: true, cancelable: true }),
      );
    });
    await deposer(page, [
      { nom: "ventes.csv", contenu: "date,ca\n2024-01-01,3\n" },
      { nom: "photo.png", contenu: "x" },
    ]);
    await expect(puces(page)).toHaveCount(4);
    await expect(puces(page).nth(2)).toContainText("remplace la source ventes");
    await bouton(page, "Retirer ventes.csv").click();
    expect(await tables(client, projet)).toEqual(["ventes"]);

    await bouton(page, "Envoyer").click();
    await expect(
      messages(page).getByText("Fichiers joints : budget.csv, Objectif été.md"),
    ).toBeVisible();
    await expect(messages(page).getByText(SANS_SCENARIO)).toBeVisible();
    expect((await tables(client, projet)).sort()).toEqual(["budget", "ventes"]);
    const recu = texteRecu(bac);
    expect(recu).toContain("« budget.csv » : source, table budget, 1 lignes, 2 colonnes");
    expect(recu).toContain("Porter Lyon à 400 000 euros.");
    expect(recu.slice(recu.lastIndexOf("Pièces jointes à ce message"))).not.toContain("4321");
    await page.reload();
    await expect(piecesDuFil(page)).toHaveText(["budget.csv", "Objectif été.md"]);
  });

  test("une pièce refusée garde le texte et les puces ; la retirer laisse partir le message", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Pièce refusée");
    await ouvrirProjet(page, projet);
    await joindre(page, [fichier("bon.csv", "x,y\n1,2\n"), fichier("vide.csv", "")]);
    await poster(page, "Un bon, un vide");
    await expect(puces(page).nth(1)).toContainText("Le fichier est vide.");
    await expect(saisie(page)).toHaveValue("Un bon, un vide");
    await expect(messages(page).getByText("Un bon, un vide")).toHaveCount(0);

    await bouton(page, "Retirer vide.csv").click();
    await saisie(page).press("Enter");
    await expect(messages(page).getByText(SANS_SCENARIO)).toBeVisible();
    await expect(piecesDuFil(page)).toHaveText(["bon.csv"]);
    expect((await tables(client, projet)).sort()).toEqual(["bon", "ventes"]);
  });

  test("un classeur à deux feuilles attend le choix, puis part sans second clic", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Classeur joint");
    await ouvrirProjet(page, projet);
    const lignes = [
      ["ville", "ca"],
      ["Lyon", 12],
    ];
    await joindre(page, [
      {
        name: "magasins.xlsx",
        mimeType: "application/octet-stream",
        buffer: classeur({ Lyon: lignes, Nantes: [...lignes, ["Nantes", 7]] }),
      },
    ]);
    await poster(page, "Voici les magasins");
    await puces(page).getByRole("button", { name: "Nantes", exact: true }).click();
    await expect(messages(page).getByText(SANS_SCENARIO)).toBeVisible();
    expect(await tables(client, projet)).toContain("magasins_nantes");
  });

  test("une pièce envoyée pendant un tour entre dans la file sans bloquer la saisie", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Pièce pendant un tour");
    await ouvrirProjet(page, projet);
    await occuperAgent(page, bac, 3_500);
    await joindre(page, [fichier("suite.csv", "x,y\n1,2\n")]);
    await poster(page, "La suite");
    const file = page.getByRole("region", { name: "File de messages" });
    await expect(file).toContainText("La suite", VITE);
    await expect(file).toContainText("suite.csv", VITE);
    await expect(saisie(page)).toBeEditable(VITE);
    await expect(saisie(page)).toHaveValue("");
    await saisie(page).fill("Un brouillon");

    await expect(messages(page).getByText("La suite")).toBeVisible();
    await expect(file).toHaveCount(0);
    await expect(piecesDuFil(page)).toHaveText(["suite.csv"]);
    await expect(saisie(page)).toHaveValue("Un brouillon");
    expect((await tables(client, projet)).sort()).toEqual(["suite", "ventes"]);
  });

  test("dans la file, une feuille se choisit et un dépôt refusé se retire", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Dépôts en file");
    await ouvrirProjet(page, projet);
    await occuperAgent(page, bac, 2_000);
    const lignes = [
      ["ville", "ca"],
      ["Lyon", 12],
    ];
    await joindre(page, [
      fichier("vide.csv", ""),
      {
        name: "magasins.xlsx",
        mimeType: "application/octet-stream",
        buffer: classeur({ Lyon: lignes, Nantes: [...lignes, ["Nantes", 7]] }),
      },
    ]);
    await poster(page, "Voici les magasins");
    await poster(page, "Puis ceci");
    const file = page.getByRole("region", { name: "File de messages" });
    await expect(file.getByRole("listitem").filter({ hasText: "Puis ceci" })).toHaveCount(1);
    // Modifier le texte pendant le dépôt ne l'interrompt pas.
    await file.getByRole("button", { name: "Modifier le message 1 de la file" }).click();
    await expect(file.getByText("Le fichier est vide.")).toBeVisible();
    await file.getByRole("textbox").fill("Voici tous les magasins");
    await file.getByRole("button", { name: "Enregistrer" }).click();
    // Le message retenu retient aussi le suivant : l'ordre est gardé.
    await expect(messages(page).getByText("Puis ceci")).toHaveCount(0);

    await file.getByRole("button", { name: "Retirer vide.csv" }).click();
    await file.getByRole("button", { name: "Nantes", exact: true }).click();
    await expect(messages(page).getByText("Puis ceci")).toBeVisible();
    await expect(messages(page).getByText("Voici tous les magasins")).toBeVisible();
    await expect(piecesDuFil(page)).toHaveText(["magasins.xlsx"]);
    expect((await tables(client, projet)).sort()).toEqual(["magasins_nantes", "ventes"]);
  });

  test("deux messages en file avec un fichier de même nom gardent chacun le leur", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Même nom deux fois");
    await ouvrirProjet(page, projet);
    await occuperAgent(page, bac, 1_500);
    const recus: string[] = [];
    for (const [question, contenu] of [
      ["Résume la première note", "Objectif : quatre cents."],
      ["Résume la seconde note", "Objectif : neuf cents."],
    ] as const) {
      await joindre(page, [fichier("notes.md", contenu)]);
      await expect(puces(page)).toHaveCount(1);
      await poster(page, question);
    }
    await expect(messages(page).getByText("Résume la seconde note")).toBeVisible();
    await expect(messages(page).getByText(SANS_SCENARIO)).toHaveCount(2);
    for (const requete of bac.modele.requetes()) {
      const texte = requete.messages.map((m) => m.texte).join("\n");
      if (texte.includes("Résume la première note")) recus.push(texte);
    }
    expect(recus[0]).toContain("quatre cents");
    expect(recus[0]).not.toContain("neuf cents");
    expect(recus.at(-1)).toContain("neuf cents");
  });

  test("dans la file, remplacer une source se confirme si la puce ne l'avait pas annoncé", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Remplacement en file");
    await ouvrirProjet(page, projet);
    // La prévision ne répond qu'une fois le message envoyé.
    let liberer = () => {};
    const porte = new Promise<void>((suite) => (liberer = suite));
    await page.route("**/constat/projet/lecture", async (route) => {
      if (route.request().postData()?.includes("prevoir_depot")) await porte;
      await route.fallback();
    });
    await occuperAgent(page, bac, 1_500);
    await joindre(page, [fichier("ventes.csv", "x,y\n1,2\n")]);
    await poster(page, "La nouvelle version");
    const file = page.getByRole("region", { name: "File de messages" });
    await expect(file).toContainText("La nouvelle version");
    liberer();
    await expect(file).toContainText("remplace la source ventes");
    const confirmer = file.getByRole("button", { name: "Remplacer la source" });
    await expect(confirmer).toBeVisible();
    await expect(messages(page).getByText("Fin du tour lent.")).toBeVisible();
    expect(await client.fichier(projet, "sources", "ventes.csv")).toContain("ville");

    await confirmer.click();
    await expect(messages(page).getByText("La nouvelle version")).toBeVisible();
    expect(await client.fichier(projet, "sources", "ventes.csv")).not.toContain("ville");
  });

  test("retirer un fichier refusé pendant le dépôt d'un autre laisse partir le message", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Retrait pendant un dépôt");
    await ouvrirProjet(page, projet);
    await occuperAgent(page, bac, 1_000);
    // Le second dépôt dure le temps de retirer le premier.
    let liberer = () => {};
    const porte = new Promise<void>((suite) => (liberer = suite));
    await page.route("**/runs/**", async (route) => {
      if (route.request().postData()?.includes("gros.csv")) await porte;
      await route.fallback();
    });
    await joindre(page, [fichier("vide.csv", ""), fichier("gros.csv", "x,y\n1,2\n")]);
    await poster(page, "Un refusé, un bon");
    const file = page.getByRole("region", { name: "File de messages" });
    await expect(file.getByText("Le fichier est vide.")).toBeVisible();
    await expect(file.getByText("dépôt en cours…")).toBeVisible();
    await file.getByRole("button", { name: "Retirer vide.csv" }).click();
    liberer();
    await expect(messages(page).getByText("Un refusé, un bon")).toBeVisible();
    await expect(piecesDuFil(page)).toHaveText(["gros.csv"]);
  });

  test("quitter une conversation rend à la saisie les messages encore en file", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("File quittée");
    await ouvrirProjet(page, projet);
    await occuperAgent(page, bac, 2_500);
    await joindre(page, [fichier("suite.csv", "x,y\n1,2\n")]);
    await poster(page, "Un long texte à garder");
    await poster(page, "Et la suite");
    await expect(page.getByRole("region", { name: "File de messages" })).toBeVisible();
    await neuve(page).click();
    await expect(saisie(page)).toHaveValue("");
    await barre(page).getByRole("list", { name: "Conversations" }).getByText("Un tour qui").click();
    await expect(saisie(page)).toHaveValue("Un long texte à garder\n\nEt la suite");
  });

  test("retirer de la file un message en dépôt laisse partir le suivant", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Dépôt abandonné"));
    await occuperAgent(page, bac, 2_500);
    await joindre(page, [fichier("suite.csv", "x,y\n1,2\n")]);
    await poster(page, "À oublier");
    await poster(page, "À garder");
    await bouton(page, "Supprimer le message 1 de la file").click();
    await expect(messages(page).getByText("À garder")).toBeVisible();
    await expect(messages(page).getByText("À oublier")).toHaveCount(0);
  });

  test("joindre un fichier pendant un tour ne retient pas les Paramètres", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Lecture pendant un tour");
    await agentLecteur(client, projet);
    await ouvrirProjet(page, projet);
    await occuperAgent(page, bac, 4_500);
    await joindre(page, [fichier("autre.csv", "x,y\n1,2\n")]);
    await expect(puces(page)).toHaveCount(1);
    await page.keyboard.press("ControlOrMeta+,");
    const parametres = page.getByRole("dialog", { name: "Paramètres" });
    await parametres.getByRole("button", { name: "Agents" }).click();
    await expect(parametres.getByText("Lit les ventes, ne compose rien")).toBeVisible(VITE);
  });
});

// --- Mentions et commandes --------------------------------------------------------------------

test.describe("mentions et commandes", () => {
  test("« @ » choisit un document au clavier, et l'agent en reçoit le texte", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Mention d'un document");
    await document(client, projet, "Comité été.md", "Le comité vise 400 000 euros.");
    await document(client, projet, "Autre note.md", "Texte à ne pas envoyer.");
    await ouvrirProjet(page, projet);
    await saisie(page).pressSequentially("Selon @COMITE");
    await expect(page.getByRole("option")).toHaveText([/Comité été/]);
    await saisie(page).press("Tab");
    await expect(saisie(page)).toHaveValue("Selon @comite-ete");
    await saisie(page).pressSequentially(" que viser ?");
    await saisie(page).press("Enter");
    await expect(messages(page).getByText(SANS_SCENARIO)).toBeVisible();
    await expect(messages(page).getByText("Comité été, cité par toi")).toBeVisible();
    expect(texteRecu(bac)).toContain("Le comité vise 400 000 euros.");
    expect(texteRecu(bac)).not.toContain("Texte à ne pas envoyer.");
  });

  test("un message qui finit par une mention part avec Entrée", async ({ page, client }) => {
    const projet = await client.exemple("Mention en fin de message");
    await document(client, projet, "Objectifs.md", "Porter Lyon à 400 000 euros.");
    await ouvrirProjet(page, projet);
    await saisie(page).pressSequentially("Que dit @obj");
    await expect(page.getByRole("option")).toHaveCount(1);
    await saisie(page).press("Enter");
    await expect(saisie(page)).toHaveValue("Que dit @objectifs");
    await saisie(page).press("Enter");
    await expect(messages(page).getByText("Que dit @objectifs")).toBeVisible(VITE);
  });

  test("une frappe juste après le choix d'une proposition reste dans l'ordre", async ({
    page,
    client,
  }) => {
    // Des images lentes, comme sur un poste chargé : le curseur ne doit pas les attendre.
    await page.addInitScript(() => {
      window.requestAnimationFrame = (suite) =>
        window.setTimeout(() => suite(performance.now()), 100);
      window.cancelAnimationFrame = (id) => window.clearTimeout(id);
    });
    const projet = await client.exemple("Frappe rapide");
    await document(client, projet, "Comité été.md", "Le comité vise 400 000 euros.");
    await ouvrirProjet(page, projet);
    await saisie(page).pressSequentially("Selon @COMITE");
    await expect(page.getByRole("option")).toHaveCount(1);
    await page.keyboard.press("Tab");
    await page.keyboard.type(" que viser ?", { delay: 25 });
    await expect(saisie(page)).toHaveValue("Selon @comite-ete que viser ?");
  });

  test("un skill choisi au clavier donne sa méthode à l'agent, un inconnu n'appelle pas le modèle", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Skill appelé");
    await client.action("definir_skill", {
      portee: "projet",
      projet,
      nom: "marges",
      description: "Lire les marges",
      consignes: "Commence toujours par la marge du web.",
    });
    await ouvrirProjet(page, projet);
    await saisie(page).pressSequentially("/mar");
    await expect(page.getByRole("option")).toHaveText([/\/marges/]);
    await saisie(page).press("Enter");
    await expect(saisie(page)).toHaveValue("/marges ");
    await saisie(page).pressSequentially("de Lyon");
    await saisie(page).press("Enter");
    await expect(messages(page).getByText(SANS_SCENARIO)).toBeVisible();
    expect(texteRecu(bac)).toContain("Méthode demandée par l'utilisateur (/marges)");
    expect(texteRecu(bac)).toContain("Commence toujours par la marge du web.");

    const appels = bac.modele.requetes().length;
    await envoyer(page, "/marge de Lyon", /Skill inconnu : \/marge\. Skills disponibles/);
    expect(bac.modele.requetes()).toHaveLength(appels);
  });

  test("un bouton copie chaque réponse, avec le texte de « /copier »", async ({
    page,
    client,
    context,
    bac,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: bac.web });
    await ouvrirProjet(page, await client.exemple("Copier une réponse"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await envoyer(page, "Autre chose", SANS_SCENARIO);
    const copier = messages(page).getByRole("button", { name: "Copier cette réponse" });
    await expect(copier).toHaveCount(2);
    await copier.first().click();
    await expect(messages(page).getByText("Réponse copiée")).toBeVisible();
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      "Bonjour. Que veux-tu regarder dans tes ventes ?",
    );
  });

  test("un seul « Nouvelle conversation » à l'écran, barre ouverte ou repliée", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Un seul bouton"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    const conversation = page.getByRole("region", { name: "Conversation", exact: true });
    const boutons = page.getByRole("button", { name: "Nouvelle conversation" });
    await expect(boutons).toHaveCount(1);
    await expect(neuve(page)).toBeVisible();

    await page.keyboard.press("ControlOrMeta+\\");
    await expect(neuve(page)).toHaveCount(0);
    await expect(boutons).toHaveCount(1);
    await conversation.getByRole("button", { name: "Nouvelle conversation" }).click();
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(0);
  });

  test("le compteur de tokens est dans « Détail du tour », pas dans l'en-tête", async ({
    page,
    client,
  }) => {
    await page.setViewportSize({ width: 1900, height: 900 });
    await ouvrirProjet(page, await client.exemple("Compteur du fil"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    const conversation = page.getByRole("region", { name: "Conversation", exact: true });
    await expect(conversation.locator("header")).not.toContainText("tokens");
    await conversation.getByRole("button", { name: "Détail du tour" }).click();
    await expect(page.getByRole("dialog").getByText(/^Conversation : .*tokens/)).toBeVisible();
  });

  test("« /copier » et « /nouveau » agissent sans rien envoyer à l'agent", async ({
    page,
    client,
    context,
    bac,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: bac.web });
    await ouvrirProjet(page, await client.exemple("Commandes locales"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    const appels = bac.modele.requetes().length;
    await poster(page, "/copier ");
    await expect
      .poll(() => page.evaluate(() => navigator.clipboard.readText()))
      .toBe("Bonjour. Que veux-tu regarder dans tes ventes ?");
    await expect(saisie(page)).toHaveValue("");
    await poster(page, "/nouveau ");
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(0);
    expect(bac.modele.requetes()).toHaveLength(appels);
  });

  test("« /nouveau » après des espaces agit ; suivi d'un texte, il ne part pas et le dit", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Commande et texte"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await poster(page, "/nouveau un truc");
    await expect(page.getByText("« /nouveau » s'envoie sans texte")).toBeVisible(VITE);
    await expect(saisie(page)).toHaveValue("/nouveau un truc");
    await expect(messages(page).getByText("/nouveau")).toHaveCount(0);
    await poster(page, "  /nouveau");
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(0);
    await expect(messages(page).getByText("Skill inconnu")).toHaveCount(0);
  });

  test("après « Nouvelle conversation » au clavier, on écrit tout de suite", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Nouvelle au clavier"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await saisie(page).focus();
    await page.keyboard.press("ControlOrMeta+n");
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(0);
    await expect(saisie(page)).toBeFocused(VITE);
    await page.keyboard.type("Et ensuite");
    await expect(saisie(page)).toHaveValue("Et ensuite", VITE);
  });
});

// --- Modèle, réflexion, agent -----------------------------------------------------------------

test.describe("modèle, réflexion et agent", () => {
  test("le modèle choisi vaut pour son fil, celui du projet pour les autres", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Modèle par fil");
    await ouvrirProjet(page, projet);
    await choisirModele(page, "Faux modèle bis");
    await envoyer(page, "Bonjour bis", "Que veux-tu regarder");
    expect(derniere(bac).modele).toBe("scenario-bis");
    await page.reload();
    await expect(selecteurModele(page)).toHaveAccessibleName(
      "Modèle : Faux modèle bis, choisi pour ce fil",
    );

    // En cours de fil, le changement se confirme ; « Annuler » ne change rien.
    await expect(messages(page).getByText("Bonjour bis")).toBeVisible();
    await choisirModele(page, "Faux modèle");
    const boite = page.getByRole("alertdialog", { name: "Passer à Faux modèle ?" });
    await boite.getByRole("button", { name: "Annuler" }).click();
    await expect(selecteurModele(page)).toHaveAccessibleName(/^Modèle : Faux modèle bis/);
    await choisirModele(page, "Faux modèle");
    await boite.getByRole("button", { name: "Changer de modèle" }).click();
    await expect(
      messages(page).getByText("Modèle changé : Faux modèle bis → Faux modèle"),
    ).toBeVisible();
    await envoyer(page, "Bonjour encore", "Que veux-tu regarder");
    expect(derniere(bac).modele).toBe("scenario");

    await client.action("definir_modele_projet", { projet, modele: "faux:scenario-bis" });
    await neuve(page).click();
    await expect(selecteurModele(page)).toHaveAccessibleName(
      "Modèle : Faux modèle bis, modèle du projet",
    );
    await envoyer(page, "Bonjour projet", "Que veux-tu regarder");
    expect(derniere(bac).modele).toBe("scenario-bis");
  });

  test("sans modèle par défaut, Entrée garde le texte et un choix pour le fil suffit", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Sans modèle par défaut");
    await client.action("retablir_reglage", { nom: "MODEL" });
    try {
      await ouvrirProjet(page, projet);
      await expect(
        page.getByRole("heading", { name: "Modèle par défaut", exact: true }),
      ).toBeVisible();
      await poster(page, "Bonjour sans modèle");
      await expect(saisie(page)).toHaveValue("Bonjour sans modèle");
      await expect(selecteurModele(page)).toHaveAccessibleName("Modèle : à choisir");
      await choisirModele(page, "Faux modèle bis");
      await expect(
        page.getByRole("heading", { name: "Modèle par défaut", exact: true }),
      ).toHaveCount(0);
      await saisie(page).press("Enter");
      await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
      expect(derniere(bac).modele).toBe("scenario-bis");

      await neuve(page).click();
      await page.getByRole("radio", { name: "Faux modèle", exact: true }).check();
      await bouton(page, "Utiliser ce modèle").click();
      await expect(selecteurModele(page)).toHaveAccessibleName(/modèle par défaut$/);
      const reglages = path.join(bac.dossier, "donnees", "reglages.json");
      expect(JSON.parse(await readFile(reglages, "utf8"))).toMatchObject({
        MODEL: "faux:scenario",
      });
    } finally {
      await client.action("definir_reglages", { valeurs: { MODEL: "faux:scenario" } });
    }
  });

  test("un fil dont le modèle a été retiré le dit avant l'envoi", async ({ page, client, bac }) => {
    const projet = await client.exemple("Modèle retiré");
    await ouvrirProjet(page, projet);
    await choisirModele(page, "Faux modèle bis");
    await envoyer(page, "Bonjour retrait", "Que veux-tu regarder");
    const connexions = path.join(bac.dossier, "donnees", "connexions.json");
    const avant = await readFile(connexions, "utf8");
    const sansBis = JSON.parse(avant) as { modeles: { id: string }[] }[];
    for (const c of sansBis) c.modeles = c.modeles.filter((m) => m.id !== "scenario-bis");
    try {
      await writeFile(connexions, JSON.stringify(sansBis));
      await page.reload();
      await expect(selecteurModele(page)).toHaveAccessibleName(/choisi pour ce fil$/);
      await expect(selecteurModele(page)).toHaveAccessibleName(/indisponible/, VITE);
    } finally {
      await writeFile(connexions, avant);
    }
  });

  test("le niveau de réflexion suit le fil, et revient avec son modèle dans un fil neuf", async ({
    page,
    client,
    bac,
  }) => {
    const manifeste = path.join(bac.dossier, "donnees", "modeles.json");
    const avant = await readFile(manifeste, "utf8").catch(() => null);
    const projet = await client.exemple("Réflexion");
    const reflexion = bouton(page, /^Réflexion : /);
    await writeFile(
      manifeste,
      JSON.stringify([
        {
          id: "faux:scenario-bis",
          nom: "Faux réflexif",
          statut: "courant",
          cache: "aucun",
          niveaux_reflexion: ["low", "medium", "high"],
        },
      ]),
    );
    try {
      await ouvrirProjet(page, projet);
      await expect(reflexion).toHaveAttribute("aria-disabled", "true");
      await choisirModele(page, "Faux réflexif");
      await reflexion.click();
      await page.getByRole("menuitemradio", { name: "Moyenne" }).click();
      await envoyer(page, "Bonjour réflexion", "Que veux-tu regarder");
      await page.reload();
      await expect(reflexion).toHaveAccessibleName("Réflexion : Moyenne");
      await neuve(page).click();
      await expect(reflexion).toHaveAccessibleName("Réflexion : Auto");
      await choisirModele(page, "Faux réflexif");
      await expect(reflexion).toHaveAccessibleName("Réflexion : Moyenne");
    } finally {
      if (avant === null) await rm(manifeste, { force: true });
      else await writeFile(manifeste, avant);
    }
  });

  test("un agent fixe le modèle et ne laisse que ses outils", async ({ page, client, bac }) => {
    const projet = await client.exemple("Agent choisi");
    await agentLecteur(client, projet);
    await ouvrirProjet(page, projet);
    await selecteurAgent(page).click();
    await page.getByRole("option", { name: "lecteur" }).click();
    await expect(selecteurModele(page)).toHaveAccessibleName(
      "Modèle : Faux modèle bis, choisi par l'agent",
    );
    await expect(selecteurModele(page)).toHaveAttribute("aria-disabled", "true");
    await envoyer(page, "Bonjour lecteur", "Que veux-tu regarder");
    await expect(messages(page).getByText("Agent : lecteur")).toBeVisible();
    expect(derniere(bac)).toMatchObject({ modele: "scenario-bis", outils: OUTILS_DU_LECTEUR });
  });

  test("un fil rouvert garde son agent, et ses limites", async ({ page, client, bac }) => {
    const projet = await client.exemple("Agent d'un fil rouvert");
    await agentLecteur(client, projet);
    await ouvrirProjet(page, projet);
    await selecteurAgent(page).click();
    await page.getByRole("option", { name: "lecteur" }).click();
    await envoyer(page, "Bonjour lecteur", "Que veux-tu regarder");
    await page.reload();
    await expect(messages(page).getByText("Agent : lecteur")).toBeVisible();
    await expect.soft(selecteurAgent(page)).toHaveAccessibleName("Agent : lecteur", VITE);
    await poster(page, "Bonjour encore");
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(2);
    expect(derniere(bac).outils).toEqual(OUTILS_DU_LECTEUR);
  });

  test("un agent supprimé se dit, et le message suivant part avec l'analyste", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Agent supprimé");
    await agentLecteur(client, projet);
    await ouvrirProjet(page, projet);
    await selecteurAgent(page).click();
    await page.getByRole("option", { name: "lecteur" }).click();
    await envoyer(page, "Bonjour lecteur", "Que veux-tu regarder");
    await client.action("supprimer_agent", { portee: "projet", projet, nom: "lecteur" });
    await page.reload();
    const disparu = page.getByText("L'agent « lecteur » n'existe plus");
    await expect(disparu).toBeVisible(VITE);
    await poster(page, "Bonjour encore");
    await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(2);
    expect(derniere(bac).outils).toContain("composer_support");
    await expect(disparu).toHaveCount(0);
    // La réponse d'avant garde le nom de l'agent qui l'a écrite.
    await expect(messages(page).getByText("Agent : lecteur")).toHaveCount(1);
  });

  test.describe("lecture du fil en échec", () => {
    test.use({ erreursAttendues: [/status of 403|ERR_CONNECTION_REFUSED/] });

    test("un message envoyé, réessayé ou mis en file garde l'agent du fil", async ({
      page,
      client,
      bac,
    }) => {
      const projet = await client.exemple("Fil illisible");
      await agentLecteur(client, projet);
      await ouvrirProjet(page, projet);
      await selecteurAgent(page).click();
      await page.getByRole("option", { name: "lecteur" }).click();
      await envoyer(page, "Bonjour lecteur", "Que veux-tu regarder");

      const alerte = page.locator("form").getByRole("alert");
      const gardeSesLimites = async (geste: () => Promise<void>, demande: string) => {
        const avant = bac.modele.requetes().length;
        await geste();
        await expect
          .poll(() => bac.modele.requetes().slice(avant).at(-1)?.messages.at(-1)?.texte)
          .toContain(demande);
        expect.soft(derniere(bac), demande).toMatchObject({
          modele: "scenario-bis",
          outils: OUTILS_DU_LECTEUR,
        });
      };
      // Ni l'état ni les événements du fil ne se lisent : l'interface ne sait pas quel agent il a.
      const lectures = /\/threads\/[^/]+\/(state|stream)/;
      const rouvrirSansLire = async () => {
        await page.route(lectures, (route) =>
          route.fulfill({ status: 403, headers: { "access-control-allow-origin": "*" } }),
        );
        await page.reload();
        await expect(alerte).toBeVisible();
        await expect(selecteurAgent(page)).toBeVisible();
        await page.unroute(lectures);
      };

      await rouvrirSansLire();
      await gardeSesLimites(() => poster(page, "Bonjour envoi"), "Bonjour envoi");

      await rouvrirSansLire();
      await page.route(toutLAgent(bac), (route) => route.abort("connectionrefused"));
      await poster(page, "Bonjour essai");
      await expect(alerte).toContainText("ne répond pas");
      await page.unroute(toutLAgent(bac));
      await gardeSesLimites(
        () => page.locator("form").getByRole("button", { name: "Réessayer" }).click(),
        "Bonjour essai",
      );

      await rouvrirSansLire();
      await occuperAgent(page, bac, 1_500);
      await gardeSesLimites(() => poster(page, "Bonjour file"), "Bonjour file");
    });

    const MODELE_CHOISI = "Modèle : Faux modèle bis, choisi pour ce fil";

    test("un fil illisible garde son modèle, et le sélecteur n'en annonce pas un autre", async ({
      page,
      client,
      bac,
    }) => {
      await ouvrirProjet(page, await client.exemple("Modèle d'un fil illisible"));
      await choisirModele(page, "Faux modèle bis");
      await envoyer(page, "Bonjour un", "Que veux-tu regarder");
      const lectures = /\/threads\/[^/]+\/(state|stream)/;
      await page.route(lectures, (route) =>
        route.fulfill({ status: 403, headers: { "access-control-allow-origin": "*" } }),
      );
      await page.reload();
      await expect(page.locator("form").getByRole("alert")).toBeVisible();
      await expect.soft(selecteurModele(page)).toHaveAccessibleName(/^Modèle : celui du fil/, VITE);
      await page.unroute(lectures);
      const avant = bac.modele.requetes().length;
      await poster(page, "Bonjour deux");
      await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
      expect.soft(derniere(bac).modele).toBe("scenario-bis");
      await expect(selecteurModele(page)).toHaveAccessibleName(MODELE_CHOISI);
      await page.reload();
      await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(2);
      await expect(selecteurModele(page)).toHaveAccessibleName(MODELE_CHOISI);
    });

    test("un fil illisible garde son niveau de réflexion", async ({ page, client, bac }) => {
      const manifeste = path.join(bac.dossier, "donnees", "modeles.json");
      const avant = await readFile(manifeste, "utf8").catch(() => null);
      const reflexion = bouton(page, /^Réflexion : /);
      const entree = {
        id: "faux:scenario",
        nom: "Faux modèle",
        statut: "courant",
        cache: "aucun",
        niveaux_reflexion: ["low", "medium", "high"],
      };
      const choisirNiveau = async (nom: string) => {
        await reflexion.click();
        await page.getByRole("menuitemradio", { name: nom }).click();
      };
      await writeFile(manifeste, JSON.stringify([entree]));
      try {
        await ouvrirProjet(page, await client.exemple("Niveau d'un fil illisible"));
        await choisirNiveau("Moyenne");
        await envoyer(page, "Bonjour un", "Que veux-tu regarder");
        // Le poste retient ensuite un autre niveau pour ce modèle.
        await neuve(page).click();
        await choisirNiveau("Poussée");
        const lectures = /\/threads\/[^/]+\/(state|stream)/;
        await page.route(lectures, (route) =>
          route.fulfill({ status: 403, headers: { "access-control-allow-origin": "*" } }),
        );
        await barre(page)
          .getByRole("button", { name: /^Bonjour un/ })
          .click();
        await expect(page.locator("form").getByRole("alert")).toBeVisible();
        await expect.soft(reflexion).toHaveAccessibleName(/celle du fil/, VITE);
        await page.unroute(lectures);
        const recues = bac.modele.requetes().length;
        await poster(page, "Bonjour deux");
        await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(recues);
        await expect(bouton(page, "Arrêter")).toHaveCount(0);
        await page.reload();
        await expect(messages(page).getByText("Que veux-tu regarder")).toHaveCount(2);
        await expect(reflexion).toHaveAccessibleName("Réflexion : Moyenne");
      } finally {
        if (avant === null) await rm(manifeste, { force: true });
        else await writeFile(manifeste, avant);
      }
    });

    test("un message envoyé avant la fin de la lecture part avec le modèle du fil", async ({
      page,
      client,
      bac,
    }) => {
      const projet = await client.exemple("Envoi pendant la lecture");
      await ouvrirProjet(page, projet);
      await choisirModele(page, "Faux modèle bis");
      await envoyer(page, "Bonjour un", "Que veux-tu regarder");
      let lire = () => {};
      const attente = new Promise<void>((suite) => (lire = suite));
      await page.route(/\/threads\/[^/]+\/state/, async (route) => {
        await attente;
        await route.continue();
      });
      await page.reload();
      await expect(selecteurModele(page)).toBeVisible();
      await expect.soft(selecteurModele(page)).toHaveAccessibleName(/^Modèle : celui du fil/, VITE);
      const avant = bac.modele.requetes().length;
      await poster(page, "Bonjour deux");
      await expect.poll(() => bac.modele.requetes().length).toBeGreaterThan(avant);
      lire();
      expect(derniere(bac).modele).toBe("scenario-bis");
      await expect(selecteurModele(page)).toHaveAccessibleName(MODELE_CHOISI);
    });
  });
});

// --- Enregistrements et carte de validation ---------------------------------------------------

test.describe("enregistrements", () => {
  test("« Annuler » retire la note de la mémoire, et l'agent l'apprend au tour suivant", async ({
    page,
    client,
    bac,
  }) => {
    const projet = await client.exemple("Note annulée");
    await ouvrirProjet(page, projet);
    await envoyer(page, "Retiens : hors taxes", "C'est retenu.");
    expect(await client.fichier(projet, "memoire.md")).toContain("Le CA s'entend hors taxes.");
    await messages(page)
      .getByRole("button", { name: /^Annuler : Mémoire/ })
      .click();
    await expect(messages(page).getByText("Annulé : élément retiré.")).toBeVisible();
    expect(await client.fichier(projet, "memoire.md")).not.toContain("hors taxes");
    await page.reload();
    await expect(messages(page).getByText("Annulé : élément retiré.")).toBeVisible();
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    expect(texteRecu(bac)).toContain("Retiré par l'utilisateur : Le CA s'entend hors taxes.");
  });

  test("la carte survit à un rechargement, se refuse au clavier et n'écrit qu'avec l'accord", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Carte de validation");
    const metriques = () => client.fichier(projet, "metriques.json");
    await ouvrirProjet(page, projet);
    await poster(page, "Garde le panier moyen");
    await expect(enregistrer(page)).toBeVisible();
    await expect(messages(page).getByText("avg(ca)")).toBeVisible();
    await page.reload();
    await expect(enregistrer(page)).toBeVisible();
    await expect(saisie(page)).toBeDisabled();
    // Le focus est sur la carte : Entrée seule n'approuve rien.
    await page.keyboard.press("Enter");
    await page.keyboard.press("Tab");
    await expect(enregistrer(page)).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
    await expect(messages(page).getByText("La métrique est traitée.")).toBeVisible();
    expect(await metriques()).not.toContain("ca_moyen");

    await poster(page, "Finalement, garde le panier moyen");
    await enregistrer(page).click();
    // L'étape refusée au premier tour, puis celle-ci.
    await expect(messages(page).getByText("Métrique : CA moyen")).toHaveCount(2);
    await expect(messages(page).getByText("La métrique est traitée.")).toHaveCount(2);
    expect(await metriques()).toContain("ca_moyen");
  });

  test("un refus sur la carte se lit en français, tout de suite et après un rechargement", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Refus sur la carte"));
    await poster(page, "Garde le panier moyen");
    await bouton(page, "Ne pas enregistrer").click();
    await expect(messages(page).getByText("La métrique est traitée.")).toBeVisible();
    await expect.soft(messages(page).getByText("non enregistré")).toBeVisible(VITE);
    await page.reload();
    await expect(messages(page).getByText("La métrique est traitée.")).toBeVisible();
    await expect(messages(page).getByText("User rejected the tool call")).toHaveCount(0, VITE);
  });
});

// --- Focus après un geste ---------------------------------------------------------------------

test.describe("après un geste, on écrit tout de suite", () => {
  /** Tape sans cliquer dans le champ, puis le vide. */
  async function ecrireSansCliquer(page: Page) {
    await expect(saisie(page)).toBeFocused(VITE);
    await page.keyboard.type("ensuite");
    await expect(saisie(page)).toHaveValue("ensuite");
    await saisie(page).fill("");
  }

  test("changer de conversation par la barre, « /nouveau » ou la palette", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Focus et fils");
    const { fil } = await client.demander(projet, "Bonjour focus");
    const reponse = messages(page).getByText("Que veux-tu regarder");
    await ouvrirProjet(page, projet);
    // Au premier chargement, la page ne prend pas le focus.
    await expect(saisie(page)).not.toBeFocused();
    await barre(page).locator(`[data-ligne="${fil}"]`).click();
    await expect(reponse).toBeVisible();
    await ecrireSansCliquer(page);
    await poster(page, "/nouveau ");
    await expect(reponse).toHaveCount(0);
    await ecrireSansCliquer(page);
    await parLaPalette(page, "sans titre", /Sans titre/);
    await expect(reponse).toBeVisible();
    await ecrireSansCliquer(page);
  });

  test("retirer une pièce, annuler un enregistrement, décider sur la carte", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Focus et contrôles"));
    await joindre(page, [fichier("autre.csv", "x,y\n1,2\n")]);
    await bouton(page, "Retirer autre.csv").click();
    await ecrireSansCliquer(page);
    await envoyer(page, "Retiens : hors taxes", "C'est retenu.");
    await messages(page)
      .getByRole("button", { name: /^Annuler : Mémoire/ })
      .click();
    await expect(messages(page).getByText("Annulé : élément retiré.")).toBeVisible();
    await ecrireSansCliquer(page);
    await poster(page, "Garde le panier moyen");
    await bouton(page, "Ne pas enregistrer").click();
    await expect(messages(page).getByText("La métrique est traitée.")).toBeVisible();
    await ecrireSansCliquer(page);
    // Le modèle sait toujours qu'il ne doit pas recommencer.
    expect(texteRecu(bac)).toContain("Ne la relance pas, sauf s'il le demande.");
  });

  test("la suite « Réessayer »", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Focus et suite"));
    await envoyer(page, "Lis le fichier interdit", "Cette lecture est refusée.");
    await bouton(page, "Réessayer").focus();
    await page.keyboard.press("Enter");
    await ecrireSansCliquer(page);
  });

  test("choisir le modèle par défaut", async ({ page, client }) => {
    const projet = await client.exemple("Focus et modèle");
    await client.action("retablir_reglage", { nom: "MODEL" });
    try {
      await ouvrirProjet(page, projet);
      await page.getByRole("radio", { name: "Faux modèle", exact: true }).check();
      await bouton(page, "Utiliser ce modèle").click();
      await expect(bouton(page, "Utiliser ce modèle")).toHaveCount(0);
      await ecrireSansCliquer(page);
    } finally {
      await client.action("definir_reglages", { valeurs: { MODEL: "faux:scenario" } });
    }
  });
});

// --- Relais d'un fil long ---------------------------------------------------------------------

test("un fil au bout de son budget se poursuit dans un fil neuf, relié à l'ancien", async ({
  page,
  client,
  bac,
}) => {
  const requete = (rang: number) => ({
    outils: [
      {
        nom: "interroger",
        args: {
          sql: "SELECT ville, sum(ca) AS ca FROM ventes GROUP BY ville",
          id: `ville-${rang}`,
          description: `CA par ville, lecture ${rang}`,
        },
      },
    ],
  });
  // Huit appels de 1 240 tokens : plus de 90 % du plus petit budget permis (10 000).
  bac.modele.ajouter([
    {
      quand: "long calcul",
      etapes: [...Array.from({ length: 7 }, (_, i) => requete(i + 1)), { texte: "Calcul fini." }],
    },
  ]);
  const projet = await client.exemple("Fil long");
  await client.action("definir_reglages", { valeurs: { BUDGET_TOKENS_PAR_FIL: 10_000 } });
  try {
    await ouvrirProjet(page, projet);
    await envoyer(page, "Lance le long calcul", "Calcul fini.");
    await bouton(page, /^Poursuivre/).click();
    const liens = page.getByRole("navigation", { name: "Conversations liées" });
    await expect(
      liens.getByRole("button", { name: "Suite de Lance le long calcul" }),
    ).toBeVisible();
    await expect(saisie(page)).toHaveValue("");
    await envoyer(page, "Bonjour la suite", "Que veux-tu regarder");
    const recu = texteRecu(bac);
    expect(recu).toContain("Relais de la conversation précédente");
    expect(recu).toContain("- ville-7 : CA par ville, lecture 7");
    expect(recu).toContain("« Lance le long calcul »");

    await liens.getByRole("button").click();
    await expect(liens).toContainText("Poursuivie dans Suite de Lance le long calcul");
    await expect(bouton(page, "Ouvrir la suite")).toBeVisible();
  } finally {
    await client.action("retablir_reglage", { nom: "BUDGET_TOKENS_PAR_FIL" });
  }
});

test("une suite retrouve son origine hors de la liste, et s'ouvre sans erreur si elle est supprimée", async ({
  page,
  client,
  bac,
}) => {
  const projet = await client.exemple("Suite et origine");
  const creerFil = async (metadata: object) => {
    const reponse = await fetch(`${bac.agent}/threads`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ metadata }),
    });
    return ((await reponse.json()) as { thread_id: string }).thread_id;
  };
  // Sans projet, l'origine n'est pas dans la liste : seule la recherche par id la trouve.
  const origine = await creerFil({ titre: "Origine lointaine" });
  const suivie = await creerFil({ projet, titre: "Suite suivie", suite_de: origine });
  const seule = await creerFil({ projet, titre: "Suite seule", suite_de: crypto.randomUUID() });
  await client.demander(projet, "Bonjour la suite", suivie);
  await client.demander(projet, "Bonjour la suite", seule);
  await ouvrirProjet(page, projet);
  const liens = page.getByRole("navigation", { name: "Conversations liées" });
  await barre(page).locator(`[data-ligne="${suivie}"]`).click();
  await expect(liens.getByRole("button", { name: "Suite de Origine lointaine" })).toBeVisible();

  const recherche = page.waitForResponse((r) => r.url().endsWith("/threads/search"));
  await barre(page).locator(`[data-ligne="${seule}"]`).click();
  await recherche;
  await expect(messages(page).getByText("Que veux-tu regarder")).toBeVisible();
  // La fixture échoue sur la moindre erreur de console : la 404 d'un fil absent en était une.
  await expect(liens).toHaveCount(0);
});

// --- Palette et liste des conversations --------------------------------------------------------

test.describe("palette et liste", () => {
  test("la palette arrête le tour, envoie la file et rouvre une conversation", async ({
    page,
    client,
    bac,
  }) => {
    await ouvrirProjet(page, await client.exemple("Palette"));
    await envoyer(page, "Bonjour à retrouver", "Que veux-tu regarder");
    await neuve(page).click();
    await occuperAgent(page, bac, 8_000);
    await poster(page, "Donne les ventes par ville");
    await expect(page.getByRole("region", { name: "File de messages" })).toBeVisible();
    await parLaPalette(page, "arreter", /Arrêter le tour/);
    await expect(bouton(page, "Envoyer la file")).toBeVisible();
    await parLaPalette(page, "file", /Envoyer la file/);
    await expect(messages(page).getByText("Lyon vend pour")).toBeVisible();
    await parLaPalette(page, "a retrouver", /Bonjour à retrouver/);
    await expect(messages(page).getByText("Bonjour à retrouver")).toBeVisible();
    await expect(messages(page).getByText("Lyon vend pour")).toHaveCount(0);
  });

  test("un skill inséré par la palette garde le brouillon", async ({ page, client }) => {
    await ouvrirProjet(page, await client.exemple("Skill par la palette"));
    await saisie(page).fill("les villes de 2024");
    await parLaPalette(page, "comparer", /\/comparer/);
    await expect(saisie(page)).toHaveValue(/^\/comparer /);
    await expect(saisie(page)).toHaveValue("/comparer les villes de 2024", VITE);
  });

  test("« Reprendre le dernier message » ne remplace jamais un brouillon", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Reprise par la palette"));
    await envoyer(page, "Bonjour", "Que veux-tu regarder");
    await saisie(page).fill("mon brouillon");
    await parLaPalette(page, "reprendre", /Reprendre le dernier message/);
    await expect(page.getByText("La saisie contient déjà un texte")).toBeVisible(VITE);
    await expect(saisie(page)).toHaveValue("mon brouillon");
    await saisie(page).fill("");
    await parLaPalette(page, "reprendre", /Reprendre le dernier message/);
    await expect(saisie(page)).toHaveValue("Bonjour");
    await expect(saisie(page)).toBeFocused(VITE);
  });

  test("changer le texte cherché quitte les résultats de la recherche", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Recherche changée");
    const { fil } = await client.demander(projet, "Bonjour recherche");
    await ouvrirProjet(page, projet);
    const filtre = barre(page).getByRole("searchbox", { name: "Filtrer les conversations" });
    await filtre.fill("regarder dans tes ventes");
    await filtre.press("Enter");
    await expect(barre(page).getByText("1 conversation trouvée.")).toBeVisible();
    await filtre.fill("sans titre");
    await expect(barre(page).getByRole("heading", { name: "Dans les messages" })).toHaveCount(
      0,
      VITE,
    );
    await expect(barre(page).locator(`[data-ligne="${fil}"]`)).toBeVisible();
  });

  test("un skill créé depuis l'ouverture du projet est dans la palette", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Skill neuf");
    await ouvrirProjet(page, projet);
    await client.action("definir_skill", {
      portee: "projet",
      projet,
      nom: "saisons",
      description: "Lire les saisons",
      consignes: "Compare les trimestres.",
    });
    // Le retour des Paramètres, où l'on crée un skill, relit déjà les agents et les modèles.
    await page.keyboard.press("ControlOrMeta+,");
    const parametres = page.getByRole("dialog", { name: "Paramètres" });
    await expect(parametres).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(parametres).toHaveCount(0);
    await page.keyboard.press("ControlOrMeta+k");
    await page.keyboard.type("saisons");
    await expect(page.getByRole("option", { name: /\/saisons/ })).toBeVisible(VITE);
  });

  test("cliquer dans la saisie pendant un renommage y laisse écrire", async ({ page, client }) => {
    const projet = await client.exemple("Renommage quitté");
    const { fil } = await client.demander(projet, "Bonjour renommage");
    await ouvrirProjet(page, projet);
    await barre(page).locator(`[data-ligne="${fil}"]`).focus();
    await page.keyboard.press("F2");
    await expect(
      page.getByRole("textbox", { name: "Nouveau titre de la conversation" }),
    ).toBeFocused();
    await saisie(page).click();
    await page.keyboard.type("bonjour");
    await expect(saisie(page)).toHaveValue("bonjour", VITE);
  });

  test("une conversation archivée se lit et se poursuit, sans « Modifier », puis revient", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Fil archivé");
    const { fil } = await client.demander(projet, "Bonjour archive");
    await ouvrirProjet(page, projet);
    const ligne = barre(page).locator(`[data-ligne="${fil}"]`);
    const menu = async (action: string) => {
      await ligne.click({ button: "right" });
      await page.getByRole("menuitem", { name: action }).click();
    };
    await ligne.click();
    await expect(bouton(page, "Modifier ce message")).toHaveCount(1);
    await menu("Archiver");
    // Archiver la conversation ouverte ferme sa vue.
    await expect(messages(page).getByText("Bonjour archive")).toHaveCount(0);
    await barre(page).getByRole("button", { name: "1 archivée" }).click();
    await ligne.click();
    await expect(messages(page).getByText("Bonjour archive")).toBeVisible();
    await expect(bouton(page, "Modifier ce message")).toHaveCount(0);
    await envoyer(page, "Donne les ventes par ville", "Lyon vend pour");
    await menu("Désarchiver");
    // L'action part une fois le menu fermé : recharger plus tôt la perdrait.
    await expect(ligne).not.toContainText("Archivée");
    await page.reload();
    await expect(ligne).toBeVisible();
    await expect(bouton(page, "Modifier ce message")).toHaveCount(2);
  });
});
