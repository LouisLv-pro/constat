import { afterEach, describe, expect, it, vi } from "vitest";
import {
  MESSAGE_ANCIEN_MOTEUR,
  ajouterSource,
  changerComposition,
  creerProjet,
  estRefusAncienMoteur,
  definirClient,
  definirGlossaire,
  definirLogo,
  definirMarque,
  definirMemoire,
  definirPolarite,
  enBase64,
  listerProjets,
  lireSupport,
  ouvrirProjet,
  supprimerMarque,
  supprimerSource,
} from "@/lib/projets";

function clientSimule(sortie: unknown) {
  const wait = vi.fn().mockResolvedValue(sortie);
  definirClient({ runs: { wait } });
  return wait;
}

afterEach(() => definirClient(undefined));

describe("lib/projets", () => {
  it("renvoie le résultat d'une réponse ok et appelle le graphe projet sans fil", async () => {
    const fiches = [{ id: "ventes", nom: "Ventes", cree_le: "2026-11-13T10:00:00" }];
    const wait = clientSimule({ ok: true, erreur: null, resultat: fiches });

    await expect(listerProjets()).resolves.toEqual(fiches);
    expect(wait).toHaveBeenCalledWith(null, "projet", { input: { action: "lister" } });
  });

  it("envoie les arguments de chaque action", async () => {
    const wait = clientSimule({
      ok: true,
      erreur: null,
      resultat: { support: { diapositives: [] }, logo: null },
    });

    await creerProjet("Ventes");
    await ouvrirProjet("ventes");
    await supprimerSource("ventes", "t");
    await definirGlossaire("ventes", "CA net : ...");
    await lireSupport("ventes", "bilan", 2);

    const entrees = wait.mock.calls.map((appel) => appel[2].input);
    expect(entrees).toEqual([
      { action: "creer", nom: "Ventes" },
      { action: "ouvrir", projet: "ventes" },
      { action: "supprimer_source", projet: "ventes", table: "t" },
      { action: "definir_glossaire", projet: "ventes", texte: "CA net : ..." },
      { action: "lire_support", projet: "ventes", support: "bilan", version: 2 },
    ]);
  });

  it("convertit une réponse ok: false en erreur portant le message du back", async () => {
    clientSimule({ ok: false, erreur: "Format non pris en charge", resultat: null });

    await expect(creerProjet("x")).rejects.toThrow("Format non pris en charge");
  });

  it("signale un serveur injoignable par un message lisible", async () => {
    definirClient({ runs: { wait: vi.fn().mockRejectedValue(new Error("fetch failed")) } });

    await expect(listerProjets()).rejects.toThrow(/serveur de l'agent/);
  });

  it("encode le fichier déposé en base64 avec son nom", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: { table: "t" } });
    const fichier = new File(["ville;ca\nLille;1,5\n"], "Ventes 2026.csv", { type: "text/csv" });

    await ajouterSource("ventes", fichier);

    expect(wait.mock.calls[0]?.[2].input).toEqual({
      action: "ajouter_source",
      projet: "ventes",
      nom_fichier: "Ventes 2026.csv",
      contenu_b64: btoa("ville;ca\nLille;1,5\n"),
    });
  });

  it("encode des octets non ASCII et un gros fichier sans perte", async () => {
    const octets = new Uint8Array(100_000).map((_, i) => i % 256);
    const encode = await enBase64(new File([octets], "gros.csv"));

    const relu = Uint8Array.from(atob(encode), (c) => c.charCodeAt(0));
    expect(relu).toEqual(octets);
  });

  it("envoie le fichier design, le logo et la suppression de la marque au graphe projet", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: null });

    await definirMarque("ventes", new File(["# design"], "DESIGN.md"));
    await definirLogo("ventes", new File(["<svg/>"], "logo.svg"));
    await supprimerMarque("ventes");

    const entrees = wait.mock.calls.map((appel) => appel[2].input);
    expect(entrees).toEqual([
      {
        action: "definir_marque",
        projet: "ventes",
        nom_fichier: "DESIGN.md",
        contenu_b64: btoa("# design"),
      },
      {
        action: "definir_logo",
        projet: "ventes",
        nom_fichier: "logo.svg",
        contenu_b64: btoa("<svg/>"),
      },
      { action: "supprimer_marque", projet: "ventes" },
    ]);
  });

  it("rend la marque et les avertissements d'un dépôt", async () => {
    const resultat = {
      marque: {
        name: "Acme",
        isDark: false,
        colors: { primary: "#112233", text: "#000000", background: "#FFFFFF" },
      },
      avertissements: ["Police introuvable"],
    };
    clientSimule({ ok: true, erreur: null, resultat });

    await expect(definirMarque("ventes", new File(["x"], "marque.json"))).resolves.toEqual(
      resultat,
    );
  });

  it("convertit un refus du back sur la marque en erreur avec son correctif", async () => {
    clientSimule({
      ok: false,
      erreur: "Contraste insuffisant.\nUtilise #595959 pour le texte.",
      resultat: null,
    });

    await expect(definirMarque("ventes", new File(["{}"], "marque.json"))).rejects.toThrow(
      /Utilise #595959/,
    );
    await expect(definirLogo("ventes", new File(["x"], "logo.png"))).rejects.toThrow(/Contraste/);
  });

  it("envoie la polarité d'une colonne et la mémoire au graphe projet", async () => {
    const wait = clientSimule({ ok: true, erreur: null, resultat: null });

    await expect(definirPolarite("ventes", "ventes_2026", "ca", "HIGHER_IS_BETTER")).resolves.toBe(
      null,
    );
    await definirMemoire("ventes", "- Exclure l'agence Test");

    const entrees = wait.mock.calls.map((appel) => appel[2].input);
    expect(entrees).toEqual([
      {
        action: "definir_polarite",
        projet: "ventes",
        table: "ventes_2026",
        colonne: "ca",
        polarite: "HIGHER_IS_BETTER",
      },
      { action: "definir_memoire", projet: "ventes", texte: "- Exclure l'agence Test" },
    ]);
  });

  it("convertit un refus de la mémoire (plafond dépassé) en erreur portant le message du back", async () => {
    clientSimule({ ok: false, erreur: "Mémoire trop longue (4000 caractères).", resultat: null });

    await expect(definirMemoire("ventes", "x")).rejects.toThrow(/4000 caractères/);
  });

  // Spec 55 : `lire_support` rend `{support, logo}` (plus de HTML).
  it("rend le support et le logo d'une version", async () => {
    const support = { format: 1, titre: "Bilan", sous_titre: null, marque: null, diapositives: [] };
    clientSimule({
      ok: true,
      erreur: null,
      resultat: { support, logo: "data:image/png;base64,AA" },
    });

    await expect(lireSupport("ventes", "bilan", 1)).resolves.toEqual({
      support,
      logo: "data:image/png;base64,AA",
    });
  });

  // Bug attrapé : une réponse de l'ancien serveur (`{html}`) passe et fait planter la visionneuse.
  it("refuse une réponse sans support lisible", async () => {
    clientSimule({ ok: true, erreur: null, resultat: { html: "<h1>Bilan</h1>" } });

    await expect(lireSupport("ventes", "bilan", 1)).rejects.toThrow(/Réponse inattendue/);
  });

  // Bug attrapé : le refus d'une version de l'ancien moteur n'est pas reconnu et le panneau ne
  // propose pas la restauration ; ou toute erreur (serveur injoignable) la propose.
  it("reconnaît le refus d'une version publiée par l'ancien moteur", async () => {
    clientSimule({ ok: false, erreur: MESSAGE_ANCIEN_MOTEUR, resultat: null });
    const refus = await lireSupport("ventes", "bilan", 1).catch((e: unknown) => e);
    expect(estRefusAncienMoteur(refus)).toBe(true);

    clientSimule({ ok: false, erreur: "Version introuvable.", resultat: null });
    const autre = await lireSupport("ventes", "bilan", 1).catch((e: unknown) => e);
    expect(estRefusAncienMoteur(autre)).toBe(false);
    expect(estRefusAncienMoteur(new Error(MESSAGE_ANCIEN_MOTEUR))).toBe(false);
  });

  // Contrat changé : `changer_composition` envoie aussi la version affichée.
  it("envoie la version affichée, le chemin du graphique et la composition choisie", async () => {
    const wait = clientSimule({
      ok: true,
      erreur: null,
      resultat: { support: "bilan", version: 4 },
    });

    await changerComposition(
      "ventes",
      "bilan",
      3,
      "sections[0].diapositives[0].graphiques[0]",
      "tableau",
    );

    expect(wait.mock.calls[0]?.[2].input).toEqual({
      action: "changer_composition",
      projet: "ventes",
      support: "bilan",
      version: 3,
      chemin: "sections[0].diapositives[0].graphiques[0]",
      composition: "tableau",
    });
  });
});
