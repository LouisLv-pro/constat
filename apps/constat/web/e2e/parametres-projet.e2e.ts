// Fenêtre Paramètres, groupe du projet : chaque rubrique est jouée comme l'utilisateur, et son effet
// est lu dans le fichier du projet, par l'agent, ou après une réouverture de la fenêtre.
import { readFile } from "node:fs/promises";
import type { Locator, Page } from "@playwright/test";
import type { ClientBac } from "./bac/client.ts";
import { expect, ouvrirProjet, saisie, test } from "./essai.ts";

const CLE_ETAT = "constat:interface:v1";

const fenetre = (page: Page) => page.getByRole("dialog", { name: "Paramètres", exact: true });
const rail = (page: Page) =>
  fenetre(page).getByRole("navigation", { name: "Rubriques des paramètres" });
const ongletDuRail = (page: Page, nom: string) => rail(page).getByRole("button", { name: nom });
const titreRubrique = (page: Page, nom: string) =>
  fenetre(page).getByRole("heading", { level: 2, name: nom, exact: true });
const gardeBrouillon = (page: Page) =>
  page.getByRole("alertdialog", { name: "Modifications non enregistrées" });

/** Ouvre l'app sur un projet, puis la fenêtre Paramètres sur une rubrique, comme au retour. */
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
  await expect(titreRubrique(page, titre)).toBeVisible();
  return fenetre(page);
}

async function choisirDansListe(page: Page, liste: Locator, valeur: string) {
  await liste.click();
  await page.getByRole("option", { name: valeur, exact: true }).click();
  await expect(liste).toContainText(valeur);
}

/** Confirme la suppression demandée, puis attend la fin de la boîte : la fenêtre est masquée avant. */
async function confirmerSuppression(page: Page) {
  const boite = page.getByRole("alertdialog");
  await boite.getByRole("button", { name: "Supprimer" }).click();
  await expect(boite).toBeHidden();
}

const fichier = (nom: string, contenu: string) => ({
  name: nom,
  mimeType: "application/octet-stream",
  buffer: Buffer.from(contenu, "utf8"),
});

const enBase64 = (texte: string) => Buffer.from(texte, "utf8").toString("base64");

async function jsonDe<T>(client: ClientBac, projet: string, ...chemin: string[]): Promise<T> {
  return JSON.parse(await client.fichier(projet, ...chemin)) as T;
}

interface Colonne {
  nom: string;
  libelle: string;
  description: string;
  unite: string;
  sensible: boolean;
  origines?: Record<string, string>;
}
interface Contrat {
  titre: string;
  description: string;
  grain: string;
  colonnes: Colonne[];
  tests?: { id: string; type: string; colonne?: string }[];
}
interface Terme {
  terme: string;
  definition: string;
  synonymes: string[];
}
interface Metrique {
  id: string;
  libelle: string;
  expression: string;
}
interface Evenement {
  debut: string;
  titre: string;
  mesures: string[];
}

const contratDe = (client: ClientBac, projet: string, table = "ventes") =>
  jsonDe<Contrat>(client, projet, "sources", `${table}.contrat.json`);
const termesDe = (client: ClientBac, projet: string) =>
  jsonDe<Terme[]>(client, projet, "glossaire.json");
const metriquesDe = (client: ClientBac, projet: string) =>
  jsonDe<Metrique[]>(client, projet, "metriques.json");
const evenementsDe = (client: ClientBac, projet: string) =>
  jsonDe<Evenement[]>(client, projet, "evenements.json");

const CLIENTS = "id,nom,email,region\n1,Ana,ana@essai.test,Nord\n2,Bob,bob@essai.test,Sud\n";
const COMMANDES = "commande,client_id,montant\n10,1,100\n11,1,50\n12,2,75\n";

test.describe("Données", () => {
  test("un champ de la source et la fiche d'une colonne attendent « Enregistrer »", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Contrat modifié");
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue.getByLabel("Titre", { exact: true }).fill("Ventes des boutiques, année pleine");
    await vue.getByRole("button", { name: /^ca nombre/ }).click();
    await vue.getByLabel("Unité de ca").fill("k€");
    await choisirDansListe(page, vue.getByLabel("Polarité de ca"), "hausse mauvaise");
    await expect(vue.getByText("3 modifications non enregistrées")).toBeVisible();
    expect((await contratDe(client, projet)).titre).toBe("Ventes mensuelles");

    await vue.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();

    const contrat = await contratDe(client, projet);
    expect(contrat.titre).toBe("Ventes des boutiques, année pleine");
    expect(contrat.colonnes.find((c) => c.nom === "ca")?.unite).toBe("k€");
    const profil = await jsonDe<{ colonnes: { nom: string; polarite?: string }[] }>(
      client,
      projet,
      "sources",
      "ventes.profil.json",
    );
    expect(profil.colonnes.find((c) => c.nom === "ca")?.polarite).toBe("LOWER_IS_BETTER");
  });

  test("le calendrier s'enregistre à part et ne retient pas le changement de source", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec("Exercice décalé", "clients.csv", CLIENTS);
    await client.action("ajouter_source", {
      projet,
      nom_fichier: "commandes.csv",
      contenu_b64: enBase64(COMMANDES),
    });
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await choisirDansListe(page, vue.getByLabel("Mois de début de l'exercice"), "juillet");
    await expect(vue.getByText("L'exercice commence en juillet et finit fin juin.")).toBeVisible();
    await vue.getByRole("button", { name: /^commandes 3/ }).click();
    await expect(vue.getByRole("list", { name: "Colonnes de commandes" })).toBeVisible();
    await vue.getByRole("button", { name: "Enregistrer le calendrier" }).click();
    await expect(vue.getByText("Calendrier enregistré.")).toBeVisible();

    const rouverte = await ouvrirRubrique(page, projet, "donnees", "Données");
    await expect(rouverte.getByLabel("Mois de début de l'exercice")).toHaveText("juillet");
  });

  test("un contrat proposé se confirme en entier, puis une colonne sensible sort de l'aperçu", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec("Contrat proposé", "clients.csv", CLIENTS);
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue.getByRole("button", { name: "À confirmer", exact: true }).click();
    await expect(vue.getByText("Colonnes (4/4)")).toBeVisible();
    await vue.getByRole("button", { name: "Tout confirmer (immédiat)" }).click();
    await expect(vue.getByText("Aucune colonne pour ce filtre.")).toBeVisible();

    const { colonnes } = await contratDe(client, projet, "clients");
    const origines = colonnes.flatMap((c) => Object.values(c.origines ?? {}));
    expect(new Set(origines)).toEqual(new Set(["utilisateur"]));

    await vue.getByRole("button", { name: "Tout", exact: true }).click();
    await vue.getByRole("button", { name: /^nom texte/ }).click();
    await vue.getByLabel("nom est sensible").check();
    await vue.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
    await vue.getByRole("button", { name: "Fiche de la source" }).click();
    await vue.getByRole("button", { name: "Afficher l'aperçu" }).click();
    const apercu = vue.getByRole("table", { name: "Aperçu des données de clients" });
    await expect(apercu.getByRole("cell", { name: "Nord" })).toBeVisible();
    await expect(apercu.getByText("Ana")).toHaveCount(0);
  });

  test("la documentation proposée n'écrit que les champs cochés", async ({ page, client }) => {
    const projet = await client.exemple("Contrat documenté");
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue.getByRole("button", { name: "Proposer une documentation" }).click();
    const relecture = vue.getByRole("region", { name: "Relecture de la proposition" });
    await relecture.getByLabel("ville : libellé").check();
    await relecture.getByRole("button", { name: "Appliquer la sélection" }).click();
    await expect(relecture).toBeHidden();

    const contrat = await contratDe(client, projet);
    expect(contrat.colonnes.find((c) => c.nom === "ville")?.libelle).toBe("Ville proposée");
    expect(contrat.titre).toBe("Ventes mensuelles");
  });

  test("un test proposé puis coché est contrôlé et reste au contrat", async ({ page, client }) => {
    const projet = await client.projetAvec("Tests de qualité", "clients.csv", CLIENTS);
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue.getByRole("button", { name: "Proposer des tests" }).click();
    const proposes = vue.getByRole("group", { name: "Tests proposés" });
    const premier = proposes.getByRole("checkbox").first();
    await premier.check();
    await proposes.getByRole("button", { name: "Ajouter les tests cochés" }).click();
    const declares = vue.getByRole("list", { name: "Tests déclarés" }).getByRole("listitem");
    await expect(declares).toHaveCount(1);
    await vue.getByRole("button", { name: "Relancer le contrôle" }).click();
    await expect(declares.first()).toContainText("réussi");
    expect((await contratDe(client, projet, "clients")).tests).toHaveLength(1);
  });

  test("un test déclaré se retire sans toucher aux autres", async ({ page, client }) => {
    const projet = await client.projetAvec("Test retiré", "clients.csv", CLIENTS);
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue.getByRole("button", { name: "Proposer des tests" }).click();
    const proposes = vue.getByRole("group", { name: "Tests proposés" });
    await proposes.getByRole("checkbox").nth(0).check();
    await proposes.getByRole("checkbox").nth(1).check();
    await proposes.getByRole("button", { name: "Ajouter les tests cochés" }).click();
    const declares = vue.getByRole("list", { name: "Tests déclarés" }).getByRole("listitem");
    await expect(declares).toHaveCount(2);
    const garde = (await contratDe(client, projet, "clients")).tests![1];

    await declares
      .first()
      .getByRole("button", { name: /^Retirer le test/ })
      .click();
    await expect(declares).toHaveCount(1);
    expect((await contratDe(client, projet, "clients")).tests).toEqual([garde]);
    // Le bouton cliqué n'est plus là : le focus reste dans le volet.
    await expect(vue.getByRole("button", { name: "Proposer des tests" })).toBeFocused();
  });

  test("une relation écartée se retrouve et se rétablit", async ({ page, client }) => {
    const projet = await client.projetAvec("Relation écartée", "clients.csv", CLIENTS);
    await client.action("ajouter_source", {
      projet,
      nom_fichier: "commandes.csv",
      contenu_b64: enBase64(COMMANDES),
    });
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    const proposees = vue.getByRole("list", { name: "Relations proposées" });
    const nombre = await proposees.getByRole("listitem").count();
    const texte = await proposees.getByRole("listitem").first().locator("span").first().innerText();
    await proposees.getByRole("button", { name: "Écarter" }).first().click();
    await expect(proposees.getByText(texte)).toHaveCount(0);

    await vue.getByRole("button", { name: "1 relation écartée" }).click();
    const ecartees = vue.getByRole("list", { name: "Relations écartées" });
    await expect(ecartees.getByRole("listitem")).toContainText([texte]);
    await ecartees.getByRole("button", { name: "Rétablir" }).click();
    await expect(proposees.getByRole("listitem")).toHaveCount(nombre);
    await expect(vue.getByRole("button", { name: /relation écartée/ })).toHaveCount(0);
  });

  test("une relation proposée se confirme, puis se retire", async ({ page, client }) => {
    const projet = await client.projetAvec("Relations", "clients.csv", CLIENTS);
    await client.action("ajouter_source", {
      projet,
      nom_fichier: "commandes.csv",
      contenu_b64: enBase64(COMMANDES),
    });
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    const proposees = vue.getByRole("list", { name: "Relations proposées" });
    await proposees.getByRole("button", { name: "Confirmer" }).first().click();
    const confirmees = vue.getByRole("list", { name: "Relations confirmées" });
    await expect(confirmees.getByRole("listitem")).toHaveCount(1);
    const statuts = async () =>
      (await client.lire<{ relations: { statut: string }[] }>("ouvrir", { projet })).relations.map(
        (r) => r.statut,
      );
    expect(await statuts()).toContain("confirmee");

    await confirmees.getByRole("button", { name: "Retirer" }).click();
    await expect(confirmees).toBeHidden();
    expect(await statuts()).not.toContain("confirmee");
  });

  test("un contrat exporté, corrigé puis réimporté applique les champs cochés", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Contrat échangé");
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue.getByRole("button", { name: "Exporter en ODCS" }).click();
    const yaml = await vue.getByLabel("Contrat ODCS de ventes").inputValue();
    expect(yaml).toContain("Ville du point de vente.");

    await vue
      .getByLabel("Fichier de contrat à importer pour ventes (ODCS ou dbt)")
      .setInputFiles(
        fichier(
          "ventes.yaml",
          yaml.replace("Ville du point de vente.", "Ville où le magasin est ouvert."),
        ),
      );
    const relecture = vue.getByRole("group", { name: "Relecture de l'import" });
    const propose = relecture
      .getByRole("listitem")
      .filter({ hasText: "Ville où le magasin est ouvert." });
    await propose.getByRole("checkbox").check();
    await relecture.getByRole("button", { name: "Appliquer la sélection" }).click();
    await expect(vue.getByText("Import appliqué.")).toBeVisible();
    const { colonnes } = await contratDe(client, projet);
    expect(colonnes.find((c) => c.nom === "ville")?.description).toBe(
      "Ville où le magasin est ouvert.",
    );
  });

  test("un contrat exporté s'efface quand le contrat change", async ({ page, client }) => {
    const projet = await client.exemple("Contrat périmé");
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    const exporte = vue.getByLabel("Contrat ODCS de ventes");
    await vue.getByRole("button", { name: "Exporter en ODCS" }).click();
    await expect(exporte).toHaveValue(/Ventes mensuelles/);
    await vue.getByLabel("Titre", { exact: true }).fill("Ventes corrigées");
    await vue.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
    await expect(exporte).toHaveCount(0);
  });

  test("la relecture d'un import reste quand on ouvre une colonne", async ({ page, client }) => {
    const projet = await client.exemple("Import relu");
    const { yaml } = await client.action<{ yaml: string }>("exporter_contrat", {
      projet,
      table: "ventes",
    });
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue
      .getByLabel("Fichier de contrat à importer pour ventes (ODCS ou dbt)")
      .setInputFiles(fichier("ventes.yaml", yaml.replace("Ville du point de vente.", "Ville.")));
    const relecture = vue.getByRole("group", { name: "Relecture de l'import" });
    const propose = relecture.getByRole("checkbox", { name: /^ville : description/i });
    await propose.check();
    await vue.getByRole("button", { name: /^ville texte/ }).click();
    await expect(relecture).toBeHidden();
    await vue.getByRole("button", { name: "Fiche de la source" }).click();
    await expect(propose).toBeChecked();
  });
});

test.describe("Vocabulaire et contexte", () => {
  test("un terme et les notes du glossaire sont retrouvés après une réouverture", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Glossaire rempli");
    const vue = await ouvrirRubrique(page, projet, "glossaire", "Glossaire");
    await vue.getByRole("button", { name: "Nouveau terme" }).click();
    const terme = vue.getByRole("form", { name: "Nouveau terme" });
    await expect(terme.getByLabel("Terme")).toBeFocused();
    await terme.getByLabel("Terme").fill("Clientèle été");
    await terme.getByLabel("Synonymes (séparés par des virgules)").fill("estivants, , saison");
    await terme.getByLabel("ventes.ville").check();
    await terme.getByRole("button", { name: "Enregistrer" }).click();
    await expect(terme).toBeHidden();
    await vue.getByLabel("Notes du glossaire métier").fill("Le CA s'entend hors taxes.");
    await vue.getByRole("button", { name: "Enregistrer les notes" }).click();
    const notes = vue.getByRole("region", { name: "Notes" });
    await expect(notes.getByRole("status")).toHaveText("Enregistré");

    const ecrit = (await termesDe(client, projet)).find((t) => t.terme === "Clientèle été");
    expect(ecrit?.synonymes).toEqual(["estivants", "saison"]);
    const rouverte = await ouvrirRubrique(page, projet, "glossaire", "Glossaire");
    await expect(rouverte.getByText("Clientèle été")).toBeVisible();
    await expect(rouverte.getByLabel("Notes du glossaire métier")).toHaveValue(
      "Le CA s'entend hors taxes.",
    );
  });

  test("une métrique fausse est refusée sans perdre la saisie, corrigée puis testée", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Métriques");
    const vue = await ouvrirRubrique(page, projet, "metriques", "Métriques");
    await vue.getByRole("button", { name: "Ajouter une métrique" }).click();
    const fiche = vue.getByRole("form", { name: "Nouvelle métrique" });
    await fiche.getByLabel("Identifiant (minuscules, chiffres et _)").fill("ca_total");
    await fiche.getByLabel("Libellé").fill("CA total");
    await fiche.getByLabel("Expression SQL d'agrégat").fill("sum(colonne_absente)");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(fiche.getByRole("alert")).toContainText("colonne_absente");
    await expect(fiche.getByLabel("Libellé")).toHaveValue("CA total");

    await fiche.getByLabel("Expression SQL d'agrégat").fill("sum(ca)");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(fiche).toBeHidden();
    await vue.getByRole("button", { name: "Tester CA total" }).click();
    await expect(vue.getByRole("status").filter({ hasText: "Valeur" })).toContainText(/608\s?880/);

    await vue.getByRole("button", { name: "Supprimer CA total" }).click();
    await confirmerSuppression(page);
    await expect
      .poll(async () => (await metriquesDe(client, projet)).map((m) => m.id))
      .toEqual(["taux_de_marge"]);
    await expect(vue.getByRole("cell", { name: "CA total" })).toHaveCount(0);
  });

  test("un CSV d'événements garde les lignes valides et dit celles qu'il refuse", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Événements");
    const vue = await ouvrirRubrique(page, projet, "contexte-metier", "Contexte métier");
    await vue.getByRole("button", { name: "Ajouter un événement" }).click();
    const fiche = vue.getByRole("form", { name: "Nouvel événement" });
    await fiche.getByLabel("Début").fill("2024-02-30");
    await fiche.getByLabel("Titre").fill("Grève des livreurs");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(vue.getByRole("alert")).toContainText("illisible");
    await fiche.getByLabel("Début").fill("2024-02-28");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(fiche).toBeHidden();

    await vue
      .getByLabel("Choisir un fichier CSV d'événements")
      .setInputFiles(
        fichier(
          "journal.csv",
          "debut;fin;titre;description;mesures\n2024-03;;Travaux à Lyon;Rue barrée;ca|marge\nhier;;Sans date;;\n",
        ),
      );
    await expect(vue.getByText("journal.csv : 1 ajouté, 1 ligne refusée.")).toBeVisible();
    await expect(vue.getByText(/Ligne 3 : date de début illisible/)).toBeVisible();
    const ecrits = await evenementsDe(client, projet);
    expect(ecrits.map((e) => e.titre)).toEqual(
      expect.arrayContaining(["Grève des livreurs", "Travaux à Lyon"]),
    );
    expect(ecrits.find((e) => e.titre === "Travaux à Lyon")?.mesures).toEqual(["ca", "marge"]);
  });

  test("les événements se lisent du plus récent au plus ancien, sans changer le fichier", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Événements triés");
    const evenement = (debut: string, titre: string) => ({
      debut,
      fin: "",
      titre,
      description: "",
      mesures: [],
    });
    const evenements = [
      evenement("2024-02-10", "Soldes"),
      evenement("2024-05-01", "Grève"),
      evenement("2023-12-24", "Noël"),
    ];
    await client.action("definir_evenements", { projet, evenements });
    const vue = await ouvrirRubrique(page, projet, "contexte-metier", "Contexte métier");
    const lignes = vue.getByRole("table", { name: "Journal des événements" }).locator("tbody tr");
    await expect(lignes).toContainText(["Grève", "Soldes", "Noël"]);

    await lignes.first().getByRole("button", { name: "Modifier Grève" }).click();
    const fiche = vue.getByRole("form", { name: "Modifier l'événement" });
    await fiche.getByLabel("Titre").fill("Grève des livreurs");
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(lignes.first()).toContainText("Grève des livreurs");
    expect((await evenementsDe(client, projet)).map((e) => e.titre)).toEqual([
      "Soldes",
      "Grève des livreurs",
      "Noël",
    ]);
  });

  test("une requête certifiée se relance, puis se retire après confirmation", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Certifiées");
    await client.demander(projet, "Donne les ventes par ville");
    await client.action("certifier_requete", {
      projet,
      analyse: "ca-par-ville",
      question: "Quelles villes vendent le plus ?",
    });
    const vue = await ouvrirRubrique(page, projet, "requetes-certifiees", "Requêtes certifiées");
    await vue.getByRole("button", { name: "Relancer" }).click();
    await expect(vue.getByText(/Relancée le/)).toBeVisible();
    await vue.getByRole("button", { name: "Retirer la certification de ca-par-ville" }).click();
    const confirmation = page.getByRole("alertdialog");
    await confirmation.getByRole("button", { name: "Annuler" }).click();
    await expect(vue.getByText("Quelles villes vendent le plus ?")).toBeVisible();
    await vue.getByRole("button", { name: "Retirer la certification de ca-par-ville" }).click();
    await confirmation.getByRole("button", { name: "Supprimer" }).click();
    await expect(vue.getByText("Aucune requête certifiée.")).toBeVisible();
    const ouvert = await client.lire<{ certifiees: unknown[] }>("ouvrir", { projet });
    expect(ouvert.certifiees).toEqual([]);
  });

  test("un document déposé montre ses sections, et son en-tête est gardé", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Connaissances");
    const vue = await ouvrirRubrique(page, projet, "connaissances", "Connaissances");
    await vue
      .getByLabel("Choisir des documents (md, txt, pdf, pptx, docx)")
      .setInputFiles([
        fichier("remises.md", "# Remises\n\nCinq pour cent.\n\n# Été\n\nFermeture en août.\n"),
        fichier("image.png", "x"),
      ]);
    await expect(vue.getByRole("alert")).toContainText("image.png");
    await expect(vue.getByRole("list", { name: "Sections du document" })).toContainText("Été");
    await vue.getByLabel("Étiquettes, séparées par une virgule (10 au plus)").fill("prix, été");
    await vue.getByRole("button", { name: "Enregistrer l'en-tête" }).click();
    await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
    const rouverte = await ouvrirRubrique(page, projet, "connaissances", "Connaissances");
    await expect(rouverte.getByRole("list", { name: "Documents du projet" })).toContainText(
      "prix, été",
    );
  });
});

test.describe("Marque", () => {
  const MARQUE = JSON.stringify({
    name: "Boutique d'été",
    colors: { primary: "#7A1F5C", accent: "#0A7E8C", text: "#1A1A1A", background: "#FFFFFF" },
    fonts: { heading: "Lora", body: "Inter" },
  });

  test("un marque.json glissé sur la zone habille le projet, sans devenir une source", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec("Marque glissée", "clients.csv", CLIENTS);
    const vue = await ouvrirRubrique(page, projet, "marque", "Marque");
    const zone = vue.getByText("ou glisse un fichier design (.md) ou un marque.json ici");
    const transfert = await page.evaluateHandle((contenu) => {
      const donnees = new DataTransfer();
      donnees.items.add(new File([contenu], "marque.json", { type: "application/json" }));
      return donnees;
    }, MARQUE);
    for (const type of ["dragenter", "dragover", "drop"])
      await zone.dispatchEvent(type, { dataTransfer: transfert });
    await expect(vue.getByText("#7A1F5C").first()).toBeVisible();
    const marque = await jsonDe<{ name: string }>(client, projet, "marque", "marque.json");
    expect(marque.name).toBe("Boutique d'été");

    await vue.getByRole("button", { name: "Retirer la marque" }).click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Retirer" }).click();
    await expect(vue.getByText("Aucune marque : les supports sortent")).toBeVisible();
    await expect(client.fichier(projet, "marque", "marque.json")).rejects.toThrow();
  });

  test("une feuille de style déposée propose des rôles, puis devient la marque", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec("Marque extraite", "clients.csv", CLIENTS);
    const vue = await ouvrirRubrique(page, projet, "marque", "Marque");
    const site = vue.getByRole("region", { name: "À partir d'un site" });
    await site
      .getByLabel("Choisir des fichiers .css ou .html")
      .setInputFiles(
        fichier(
          "site.css",
          ":root{--primary:#0B3D91}body{color:#1A1A1A;background:#FFFFFF;font-family:Inter}h1{color:#0B3D91;font-family:Lora}a{color:#F2A900}",
        ),
      );
    await expect(site.getByText("site.css")).toBeVisible();
    await site.getByRole("button", { name: "Extraire" }).click();
    await choisirDansListe(page, site.getByLabel("Rôle Primaire"), "#0B3D91");
    await choisirDansListe(page, site.getByLabel("Rôle Titres"), "Lora");
    await choisirDansListe(page, site.getByLabel("Rôle Corps"), "Inter");
    await site.getByLabel("Nom de la marque").fill("Maison extraite");
    await site.getByRole("button", { name: "Enregistrer la marque" }).click();
    await expect(site.getByText("Marque enregistrée.")).toBeVisible();
    const marque = await jsonDe<{ name: string; colors: { primary: string } }>(
      client,
      projet,
      "marque",
      "marque.json",
    );
    expect(marque.name).toBe("Maison extraite");
    expect(marque.colors.primary.toUpperCase()).toBe("#0B3D91");
  });
});

test.describe("Suivi du projet", () => {
  test("une automatisation rejouée publie une version et l'affiche", async ({ page, client }) => {
    const projet = await client.exemple("Automatisation");
    await client.demander(projet, "Fais un support");
    await client.action("creer_automatisation", {
      projet,
      support: "ventes-des-boutiques",
      version: 1,
      titre: "Ventes du mois",
    });
    const vue = await ouvrirRubrique(page, projet, "automatisations", "Automatisations");
    await expect(vue.getByText("Dernière exécution : jamais")).toBeVisible();
    await vue.getByRole("button", { name: "Rejouer" }).click();
    await expect(vue).toBeHidden();
    await expect(page.getByRole("complementary", { name: "Support" })).toBeVisible();
    const fiche = await jsonDe<{ version: number }>(
      client,
      projet,
      "supports",
      "ventes-des-boutiques",
      "v2",
      "fiche.json",
    );
    expect(fiche.version).toBe(2);
  });

  test("le contexte affiché suit la mémoire et se copie en entier", async ({
    page,
    context,
    client,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    const projet = await client.exemple("Contexte lu");
    const vue = await ouvrirRubrique(page, projet, "contexte", "Contexte");
    await expect(vue.getByRole("progressbar").first()).toBeVisible();
    await client.action("definir_memoire", { projet, texte: "Repère de lecture : 7Z." });
    await vue.getByRole("button", { name: "Actualiser" }).click();
    await expect(vue.getByText("Repère de lecture : 7Z.")).toBeVisible();
    await vue.getByRole("button", { name: "Copier" }).click();
    await expect(vue.getByRole("button", { name: "Copié" })).toBeVisible();
    const copie = await page.evaluate(() => navigator.clipboard.readText());
    const { contexte } = await client.lire<{ contexte: string }>("lire_contexte", { projet });
    expect(copie).toBe(contexte);
  });

  test("un refus de support du journal devient un cas témoin dans le projet", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Journal");
    await client.demander(projet, "Montre un support refusé");
    const vue = await ouvrirRubrique(page, projet, "journal", "Journal");
    await vue.getByRole("button", { name: /^En faire un cas témoin/ }).click();
    const compteRendu = vue.getByRole("status").filter({ hasText: "Cas témoin enregistré" });
    await expect(compteRendu).toBeVisible();
    const nom = /cas\/(\S+\.json)/.exec(await compteRendu.innerText())?.[1] ?? "";
    const cas = await jsonDe<{ type: string }>(client, projet, "cas", nom);
    expect(cas.type).toBe("refus_support");
  });

  test("le projet s'exporte sans ses lignes, et ne quitte le mode sensible qu'après accord", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec("Sensible", "clients.csv", CLIENTS);
    const sensible = async () =>
      (await client.lire<{ sensible: boolean }>("ouvrir", { projet })).sensible;
    const vue = await ouvrirRubrique(page, projet, "confidentialite", "Confidentialité");
    const telechargement = page.waitForEvent("download");
    await vue.getByRole("button", { name: "Exporter le projet (OKF)" }).click();
    const recu = await telechargement;
    expect(recu.suggestedFilename()).toMatch(/\.zip$/);
    await expect(vue.getByText(/fiches? exportées?, sans les données\./)).toBeVisible();
    const octets = await readFile(await recu.path());
    expect(octets.subarray(0, 2).toString("latin1")).toBe("PK");
    expect(octets.includes("clients.csv")).toBe(false);

    const bascule = vue.getByRole("switch", { name: "Projet sensible" });
    await bascule.click();
    await expect(vue.getByText("Mode projet sensible activé.")).toBeVisible();
    expect(await sensible()).toBe(true);

    await bascule.click();
    const confirmation = page.getByRole("alertdialog");
    await confirmation.getByRole("button", { name: "Annuler" }).click();
    await expect(bascule).toBeChecked();
    expect(await sensible()).toBe(true);
    await bascule.click();
    await confirmation.getByRole("button", { name: "Désactiver le mode sensible" }).click();
    await expect(vue.getByText("Mode projet sensible désactivé.")).toBeVisible();
    expect(await sensible()).toBe(false);
  });
});

test.describe("Fenêtre et brouillons", () => {
  test("la garde retient une saisie : annuler, enregistrer, puis abandonner", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Brouillons");
    const vue = await ouvrirRubrique(page, projet, "memoire", "Mémoire");
    const memoire = vue.getByLabel("Mémoire du projet");
    await memoire.fill("Première version");
    await expect(ongletDuRail(page, "Mémoire")).toContainText("(modifications non enregistrées)");

    await ongletDuRail(page, "Glossaire").click();
    await gardeBrouillon(page).getByRole("button", { name: "Annuler" }).click();
    await expect(memoire).toHaveValue("Première version");

    // Un enregistrement refusé garde la rubrique et la saisie.
    await memoire.fill("é".repeat(4001));
    await ongletDuRail(page, "Glossaire").click();
    await gardeBrouillon(page).getByRole("button", { name: "Enregistrer" }).click();
    await expect(vue.getByRole("alert")).toContainText("Mémoire pleine");
    await expect(memoire).toHaveValue("é".repeat(4001));

    await memoire.fill("Première version");
    await ongletDuRail(page, "Glossaire").click();
    await gardeBrouillon(page).getByRole("button", { name: "Enregistrer" }).click();
    await expect(titreRubrique(page, "Glossaire")).toBeVisible();
    expect(await client.fichier(projet, "memoire.md")).toBe("Première version");

    await ongletDuRail(page, "Mémoire").click();
    await memoire.fill("Seconde version");
    await page.keyboard.press("Escape");
    await expect(gardeBrouillon(page)).toBeVisible();
    await gardeBrouillon(page).getByRole("button", { name: "Abandonner" }).click();
    await expect(vue).toBeHidden();
    expect(await client.fichier(projet, "memoire.md")).toBe("Première version");
  });

  test("le rail se parcourt au clavier et sa recherche ignore les accents", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Clavier");
    await ouvrirRubrique(page, projet, "donnees", "Données");
    await ongletDuRail(page, "Données").focus();
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowDown");
    await expect(ongletDuRail(page, "Métriques")).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(titreRubrique(page, "Métriques")).toBeVisible();

    const recherche = rail(page).getByRole("searchbox", { name: "Rechercher une rubrique" });
    await recherche.fill("evenements");
    await expect(rail(page).getByRole("listitem")).toHaveCount(2);
    await recherche.press("Enter");
    await expect(titreRubrique(page, "Contexte métier")).toBeVisible();
    await recherche.fill("zzz");
    await expect(rail(page).getByText("Aucune rubrique")).toBeVisible();

    await page.keyboard.press("Escape");
    await expect(fenetre(page)).toBeHidden();
    await expect(page.getByRole("button", { name: "Paramètres" })).toBeFocused();
  });

  test("à la fermeture, le focus revient d'où il vient, sinon à la saisie du message", async ({
    page,
    client,
  }) => {
    await ouvrirProjet(page, await client.exemple("Focus rendu"));
    const allerRetour = async () => {
      await page.keyboard.press("ControlOrMeta+,");
      await expect(fenetre(page)).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(fenetre(page)).toBeHidden();
    };
    await saisie(page).focus();
    await allerRetour();
    await expect(saisie(page)).toBeFocused();

    // Barre masquée : pas de roue, et rien n'avait le focus.
    await page.setViewportSize({ width: 600, height: 900 });
    await expect(page.getByRole("button", { name: "Paramètres" })).toHaveCount(0);
    await saisie(page).blur();
    await allerRetour();
    await expect(saisie(page)).toBeFocused();
  });

  test("une rubrique s'ouvre en haut, même après une rubrique défilée", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Défilement");
    await client.action("definir_termes", {
      projet,
      termes: Array.from({ length: 30 }, (_, i) => ({ terme: `Terme ${i + 1}` })),
    });
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    const position = (nom: string) =>
      vue.getByRole("region", { name: nom, exact: true }).evaluate((e) => e.scrollTop);
    await vue.getByRole("region", { name: "Données", exact: true }).hover();
    await page.mouse.wheel(0, 500);
    await expect.poll(() => position("Données")).toBeGreaterThan(300);
    await ongletDuRail(page, "Glossaire").click();
    await expect(titreRubrique(page, "Glossaire")).toBeInViewport();
    expect(await position("Glossaire")).toBe(0);
  });
});

test.describe("Saisies à ne pas perdre", () => {
  test("supprimer un terme pendant la modification d'un autre n'en écrase aucun", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Termes décalés");
    await client.action("definir_termes", {
      projet,
      termes: ["Alpha", "Beta", "Gamma"].map((terme) => ({
        terme,
        definition: `Définition de ${terme}`,
        synonymes: [],
        formule: "",
        colonnes: [],
      })),
    });
    const vue = await ouvrirRubrique(page, projet, "glossaire", "Glossaire");
    await vue.getByRole("button", { name: "Modifier le terme Beta" }).click();
    const fiche = vue.getByRole("form", { name: "Modifier le terme" });
    await fiche.getByLabel("Définition").fill("Définition corrigée");
    // La fenêtre bloque les autres lignes pendant la saisie : la suppression vient d'ailleurs.
    await client.action("definir_termes", {
      projet,
      termes: (await termesDe(client, projet)).slice(1),
    });
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(fiche).toBeHidden();
    await expect(vue.getByRole("button", { name: "Supprimer le terme Alpha" })).toHaveCount(0);
    expect((await termesDe(client, projet)).map((t) => `${t.terme} : ${t.definition}`)).toEqual([
      "Beta : Définition corrigée",
      "Gamma : Définition de Gamma",
    ]);
  });

  test("supprimer un événement pendant la modification d'un autre n'en écrase aucun", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Événements décalés");
    await client.action("definir_evenements", {
      projet,
      evenements: ["Alpha", "Beta", "Gamma"].map((titre, i) => ({
        debut: `2024-0${i + 1}`,
        fin: null,
        titre,
        description: "",
        mesures: [],
      })),
    });
    const vue = await ouvrirRubrique(page, projet, "contexte-metier", "Contexte métier");
    await vue.getByRole("button", { name: "Modifier Beta" }).click();
    const fiche = vue.getByRole("form", { name: "Modifier l'événement" });
    await fiche.getByLabel("Titre").fill("Beta corrigé");
    await client.action("definir_evenements", {
      projet,
      evenements: (await evenementsDe(client, projet)).slice(1),
    });
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(fiche).toBeHidden();
    await expect(vue.getByRole("cell", { name: "Alpha" })).toHaveCount(0);
    expect((await evenementsDe(client, projet)).map((e) => e.titre)).toEqual([
      "Beta corrigé",
      "Gamma",
    ]);
  });

  test("une métrique supprimée ne revient pas quand une autre est enregistrée", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Métriques périmées");
    await client.action("definir_metriques", {
      projet,
      metriques: ["un", "deux"].map((id) => ({
        id,
        libelle: `Métrique ${id}`,
        description: "",
        table: "ventes",
        expression: "sum(ca)",
        filtre: "",
        unite: "EUR",
        polarite: "HIGHER_IS_BETTER",
        synonymes: [],
      })),
    });
    const vue = await ouvrirRubrique(page, projet, "metriques", "Métriques");
    await vue.getByRole("button", { name: "Modifier Métrique un" }).click();
    const fiche = vue.getByRole("form", { name: "Modifier la métrique" });
    await fiche.getByLabel("Libellé").fill("Métrique une");
    await client.action("definir_metriques", {
      projet,
      metriques: (await metriquesDe(client, projet)).slice(0, 1),
    });
    await fiche.getByRole("button", { name: "Enregistrer" }).click();
    await expect(fiche).toBeHidden();
    await expect(vue.getByRole("cell", { name: "Métrique deux" })).toHaveCount(0);
    expect((await metriquesDe(client, projet)).map((m) => m.libelle)).toEqual(["Métrique une"]);
  });

  test("une proposition appliquée sur une fiche modifiée survit à l'enregistrement", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("Proposition sur brouillon");
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    const proposer = vue.getByRole("button", { name: "Proposer une documentation" });
    const relecture = vue.getByRole("region", { name: "Relecture de la proposition" });
    const appliquer = relecture.getByRole("button", { name: "Appliquer la sélection" });
    await proposer.click();
    await relecture.getByLabel("ville : libellé").check();
    // La fiche est modifiée après la proposition : ni l'une ni l'autre action ne part.
    await vue.getByRole("textbox", { name: "Titre", exact: true }).fill("Titre en cours");
    await expect(proposer).toBeDisabled();
    await expect(proposer).toHaveAccessibleDescription(/modifications non enregistrées/);
    await expect(appliquer).toBeDisabled();
    const enregistrer = vue.getByRole("button", { name: "Enregistrer", exact: true });
    if (await enregistrer.isEnabled()) {
      await enregistrer.click();
      await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
    }
    await appliquer.click();
    await expect(relecture).toBeHidden();
    const contrat = await contratDe(client, projet);
    expect(contrat.titre).toBe("Titre en cours");
    expect(contrat.colonnes.find((c) => c.nom === "ville")?.libelle).toBe("Ville proposée");
  });

  test("un champ rempli pendant la relecture d'un import n'est pas écrasé", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec("Import dépassé", "clients.csv", CLIENTS);
    const { yaml } = await client.action<{ yaml: string }>("exporter_contrat", {
      projet,
      table: "clients",
    });
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue
      .getByLabel("Fichier de contrat à importer pour clients (ODCS ou dbt)")
      .setInputFiles(
        fichier(
          "clients.yaml",
          yaml.replace(/( *)- name: (nom|region)\n/g, "$&$1  description: Texte du fichier.\n"),
        ),
      );
    const relecture = vue.getByRole("group", { name: "Relecture de l'import" });
    const nom = relecture.getByRole("checkbox", { name: "nom : description" });
    const region = relecture.getByRole("checkbox", { name: "region : description" });
    await expect(nom).toBeChecked();
    await region.uncheck();

    await vue.getByRole("button", { name: /^nom texte/ }).click();
    await vue.getByLabel("Description").fill("Saisie après la proposition.");
    await vue.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
    await vue.getByRole("button", { name: "Fiche de la source" }).click();
    await expect(relecture.getByText("Saisie après la proposition.")).toBeVisible();
    await expect(nom).not.toBeChecked();
    // Le choix fait à la main sur un champ inchangé reste.
    await expect(region).not.toBeChecked();
  });

  test("un champ rempli pendant la relecture d'une proposition n'est pas écrasé", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec(
      "Proposition dépassée",
      "ventes.csv",
      "ville,ca\nLyon,3\nNantes,4\n",
    );
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue.getByRole("button", { name: "Proposer une documentation" }).click();
    const relecture = vue.getByRole("region", { name: "Relecture de la proposition" });
    const description = relecture.getByLabel("Description", { exact: true });
    await expect(description).toBeChecked();
    await vue.getByRole("textbox", { name: "Description", exact: true }).fill("Écrite à la main.");
    await vue.getByRole("button", { name: "Enregistrer", exact: true }).click();
    await expect(vue.getByRole("status").filter({ hasText: "Enregistré" })).toBeVisible();
    await expect(description).not.toBeChecked();
    await expect(relecture.getByText("Écrite à la main.")).toBeVisible();
    await relecture.getByRole("button", { name: "Appliquer la sélection" }).click();
    await expect(relecture).toBeHidden();
    expect((await contratDe(client, projet)).description).toBe("Écrite à la main.");
  });

  test("les synonymes d'un import gardent un terme ajouté pendant la relecture", async ({
    page,
    client,
  }) => {
    const projet = await client.projetAvec("Synonymes importés", "clients.csv", CLIENTS);
    const { yaml } = await client.action<{ yaml: string }>("exporter_contrat", {
      projet,
      table: "clients",
    });
    const vue = await ouvrirRubrique(page, projet, "donnees", "Données");
    await vue
      .getByLabel("Fichier de contrat à importer pour clients (ODCS ou dbt)")
      .setInputFiles(
        fichier(
          "clients.yaml",
          yaml.replace(/( *)- name: region\n/, "$&$1  synonyms:\n$1    - secteur\n"),
        ),
      );
    const relecture = vue.getByRole("group", { name: "Relecture de l'import" });
    await expect(relecture.getByText("secteur")).toBeVisible();
    // L'ajout vient d'une autre conversation : l'interface ne l'a pas lu.
    await client.action("definir_termes", { projet, termes: [{ terme: "Panier moyen" }] });
    await relecture.getByRole("button", { name: "Appliquer la sélection" }).click();
    await expect(relecture).toBeHidden();
    const termes = await termesDe(client, projet);
    expect(termes.map((t) => t.terme)).toContain("Panier moyen");
    expect(termes.flatMap((t) => t.synonymes)).toContain("secteur");
  });

  test("déposer un document ne jette pas l'en-tête en cours de saisie", async ({
    page,
    client,
  }) => {
    const projet = await client.exemple("En-tête en cours");
    await client.action("ajouter_document", {
      projet,
      nom_fichier: "tarifs.md",
      contenu_b64: enBase64("# Tarifs\n\nPrix de vente."),
    });
    const vue = await ouvrirRubrique(page, projet, "connaissances", "Connaissances");
    await vue.getByRole("button", { name: /^tarifs/i }).click();
    const description = vue.getByRole("textbox", { name: /^Description/ });
    await description.fill("Les prix de l'été");
    await vue
      .getByLabel("Choisir des documents (md, txt, pdf, pptx, docx)")
      .setInputFiles(fichier("remises.md", "# Remises\n\nCinq pour cent."));
    // La garde, ouverte par-dessus, cache la fenêtre aux repères par rôle.
    await expect(
      page.getByRole("button", { name: /^remises/i, includeHidden: true }),
    ).toBeAttached();
    // Garde ouverte, ou fiche gardée : la saisie doit rester lisible.
    expect(
      (await gardeBrouillon(page).isVisible()) ||
        (await description.inputValue()) === "Les prix de l'été",
    ).toBe(true);
  });

  for (const { id, titre, ouvrir, bloques } of [
    {
      id: "glossaire",
      titre: "Glossaire",
      ouvrir: "Modifier le terme Marge",
      bloques: ["Nouveau terme", "Modifier le terme Canal", "Supprimer le terme Canal"],
    },
    {
      id: "contexte-metier",
      titre: "Contexte métier",
      ouvrir: "Modifier Soldes",
      bloques: ["Ajouter un événement", "Modifier Travaux", "Supprimer Travaux"],
    },
    {
      id: "metriques",
      titre: "Métriques",
      ouvrir: "Modifier Taux de marge",
      bloques: ["Ajouter une métrique", "Supprimer Taux de marge"],
    },
  ])
    test(`${titre} : un formulaire ouvert bloque les autres lignes jusqu'à « Annuler »`, async ({
      page,
      client,
    }) => {
      const projet = await client.exemple(`Formulaire ouvert, ${titre}`);
      await client.action("definir_evenements", {
        projet,
        evenements: ["Soldes", "Travaux"].map((nom) => ({ debut: "2024-01", titre: nom })),
      });
      const vue = await ouvrirRubrique(page, projet, id, titre);
      await vue.getByRole("button", { name: ouvrir }).click();
      for (const nom of bloques)
        await expect(vue.getByRole("button", { name: nom })).toBeDisabled();

      await vue.getByRole("form").getByRole("button", { name: "Annuler" }).click();
      for (const nom of bloques) await expect(vue.getByRole("button", { name: nom })).toBeEnabled();
    });

  test("un terme ne se supprime qu'après confirmation", async ({ page, client }) => {
    const projet = await client.exemple("Terme supprimé");
    const vue = await ouvrirRubrique(page, projet, "glossaire", "Glossaire");
    const noms = async () => (await termesDe(client, projet)).map((t) => t.terme);
    await vue.getByRole("button", { name: "Supprimer le terme Canal" }).click();
    const boite = page.getByRole("alertdialog", { name: /Canal/ });
    await boite.getByRole("button", { name: "Annuler" }).click();
    await expect(boite).toBeHidden();
    expect(await noms()).toEqual(["Marge", "Canal"]);

    await vue.getByRole("button", { name: "Supprimer le terme Canal" }).click();
    await confirmerSuppression(page);
    await expect(vue.getByRole("button", { name: "Supprimer le terme Canal" })).toHaveCount(0);
    expect(await noms()).toEqual(["Marge"]);
  });

  test("une note retenue dans une autre conversation survit à l'enregistrement de la mémoire", async ({
    page,
    client,
    bac,
  }) => {
    bac.modele.ajouter([
      {
        quand: "retiens la remise",
        etapes: [
          { outils: [{ nom: "memoriser", args: { note: "Remise comprise dans le CA." } }] },
          { texte: "C'est noté." },
        ],
      },
    ]);
    const projet = await client.exemple("Mémoire d'un autre fil");
    const vue = await ouvrirRubrique(page, projet, "memoire", "Mémoire");
    await vue.getByLabel("Mémoire du projet").fill("Montants en k€");
    // Rien ne le dit à l'interface : ce tour n'est pas celui de la conversation ouverte.
    await client.demander(projet, "Retiens la remise : elle est comprise dans le CA.");
    await vue.getByRole("button", { name: "Enregistrer la mémoire" }).click();
    await expect(vue.getByRole("status")).toHaveText("Enregistré");
    expect(await client.fichier(projet, "memoire.md")).toMatch(
      /^Montants en k€\n- .* : Remise comprise dans le CA\.\n$/,
    );
  });

  test("une note retenue par l'agent pendant la saisie de la mémoire est gardée", async ({
    page,
    client,
    bac,
  }) => {
    // Le tour attend assez pour ouvrir la Mémoire et commencer à écrire.
    bac.modele.ajouter([
      {
        quand: "retiens la livraison",
        etapes: [
          {
            attente: 4000,
            outils: [{ nom: "memoriser", args: { note: "Livraison comprise dans le CA." } }],
          },
          { texte: "C'est noté." },
        ],
      },
    ]);
    const projet = await client.exemple("Mémoire partagée");
    await ouvrirRubrique(page, projet, "memoire", "Mémoire");
    await page.keyboard.press("Escape");
    await saisie(page).fill("Retiens la livraison : elle est comprise dans le CA.");
    await saisie(page).press("Enter");
    await expect(page.getByRole("button", { name: "Arrêter" })).toBeVisible();

    await page.getByRole("button", { name: "Paramètres" }).click();
    const vue = fenetre(page);
    const memoire = vue.getByLabel("Mémoire du projet");
    await memoire.click();
    await memoire.pressSequentially("Montants en k");
    await expect(vue.getByRole("status")).toContainText("ajoutée");
    // La frappe reprend là où elle était, pas dans la note de l'agent.
    await page.keyboard.type("€");
    await expect(memoire).toHaveValue(/^Montants en k€\n- .* : Livraison comprise dans le CA\.\n$/);
    await vue.getByRole("button", { name: "Enregistrer la mémoire" }).click();
    await expect(vue.getByRole("status")).toHaveText("Enregistré");
    expect(await client.fichier(projet, "memoire.md")).toMatch(
      /^Montants en k€\n- .* : Livraison comprise dans le CA\.\n$/,
    );
  });
});
