import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";

// Spec 49, « Collage tabulaire » :
// coller dans la saisie un texte de plus de `SEUIL_COLLAGE` (4000 caractères) qui a la forme d'un
// tableau (au moins 5 lignes au même nombre de séparateurs : tabulation, point-virgule ou virgule)
// n'insère rien. Une boîte propose : « Enregistrer comme source » (nom à saisir, puis
// `ajouter_source` avec un contenu CSV), « Coller quand même », « Annuler ». Un collage plus
// court, ou sans forme de tableau, s'insère comme aujourd'hui.
//
// Forme fixée par ces tests (module pur `features/chat/collage.ts`) :
// - `SEUIL_COLLAGE` : 4000 ; `LIGNES_MIN_TABLEAU` : 5 ;
// - `SeparateurTableau` : `"\t" | ";" | ","` ;
// - `detecterCollageTabulaire(texte, seuil?)` ->
//   `{ separateur: SeparateurTableau, lignes: number, colonnes: number } | null` ;
// - `versCsvSource(texte, separateur)` -> `string` (CSV UTF-8 séparé par virgule, champs échappés) ;
// - `enregistrerCollageCommeSource(projet, nom, texte, separateur)` -> appelle `ajouterSource`
//   avec un fichier `<nom>.csv` et le CSV normalisé (refuse un nom vide) ;
// - `creerControleurCollage({ inserer, enregistrerSource })` ->
//   `{ coller(texte), enAttente(), collerQuandMeme(), annuler(), enregistrerCommeSource(nom) }`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type SeparateurTableau = "\t" | ";" | ",";

interface DetectionTableau {
  separateur: SeparateurTableau;
  lignes: number;
  colonnes: number;
}

interface CollageEnAttente {
  texte: string;
  separateur: SeparateurTableau;
  lignes: number;
  colonnes: number;
}

interface ControleurCollage {
  coller: (texte: string) => { intercepte: boolean };
  enAttente: () => CollageEnAttente | null;
  collerQuandMeme: () => void;
  annuler: () => void;
  enregistrerCommeSource: (nom: string) => Promise<boolean>;
}

interface ModuleCollage {
  SEUIL_COLLAGE: number;
  LIGNES_MIN_TABLEAU: number;
  detecterCollageTabulaire: (texte: string, seuil?: number) => DetectionTableau | null;
  versCsvSource: (texte: string, separateur: SeparateurTableau) => string;
  enregistrerCollageCommeSource: (
    projet: string,
    nom: string,
    texte: string,
    separateur: SeparateurTableau,
  ) => Promise<projets.ResultatSource>;
  creerControleurCollage: (callbacks: {
    inserer: (texte: string) => void;
    enregistrerSource: (nomFichier: string, csv: string) => unknown;
  }) => ControleurCollage;
}

const CHEMIN = "./collage";

async function charger(): Promise<ModuleCollage> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleCollage;
}

function tableau(
  nbLignes: number,
  separateur: SeparateurTableau = "\t",
  finLigne = "\n",
  celluleLarge = "Paris-Nord",
): string {
  const lignes = [`ville${separateur}mois${separateur}ca`];
  for (let i = 1; i < nbLignes; i++) {
    lignes.push(
      `${celluleLarge}-${String(i).padStart(3, "0")}${separateur}2026-01${separateur}${100 + i}`,
    );
  }
  return lignes.join(finLigne);
}

const PROFIL_OK = { table: "ventes_q1", fichier: "ventes_q1.csv", lignes: 199, colonnes: [] };

afterEach(() => projets.definirClient(undefined));

describe("detecterCollageTabulaire", () => {
  // Bug attrapé : un collage tabulé de 200 lignes (> 4000 car) n'est pas reconnu, ou les trois
  // séparateurs (tabulation, point-virgule, virgule) ne sont pas tous détectés.
  it.each<SeparateurTableau>(["\t", ";", ","])(
    "détecte un tableau de 200 lignes séparé par %j au-dessus de SEUIL_COLLAGE",
    async (sep) => {
      const { detecterCollageTabulaire, SEUIL_COLLAGE } = await charger();
      const texte = tableau(200, sep);

      expect(SEUIL_COLLAGE).toBe(4000);
      expect(texte.length).toBeGreaterThan(SEUIL_COLLAGE);
      expect(detecterCollageTabulaire(texte)).toEqual({
        separateur: sep,
        lignes: 200,
        colonnes: 3,
      });
    },
  );

  // Bug attrapé : un tableau copié depuis Excel sous Windows (`\r\n` + saut de ligne final) est
  // raté parce que la dernière ligne vide casse l'égalité du nombre de séparateurs.
  it("tolère les fins de ligne Windows (\\r\\n) et une ligne vide finale", async () => {
    const { detecterCollageTabulaire } = await charger();
    const texte = tableau(200, "\t", "\r\n") + "\r\n";

    expect(detecterCollageTabulaire(texte)).toEqual({
      separateur: "\t",
      lignes: 200,
      colonnes: 3,
    });
  });

  // Bug attrapé : borne `>=` au lieu de `>` sur `SEUIL_COLLAGE` (4000 caractères), ce qui bloque
  // un texte de exactement 4000 caractères.
  it("applique strictement plus de 4000 caractères (4000 passe, 4001 est intercepté)", async () => {
    const { detecterCollageTabulaire } = await charger();
    // 5 lignes à 2 tabulations : 5 * 799 + 4 retours à la ligne = 3999, plus un caractère dans la
    // première ligne pour tomber sur 4000 exactement.
    const base = Array.from(
      { length: 5 },
      (_, i) => `a${i}\t${"x".repeat(i === 0 ? 795 : 794)}\tb`,
    ).join("\n");
    expect(base.length).toBe(4000);
    const unDePlus = base + "c";
    expect(unDePlus.length).toBe(4001);

    expect(detecterCollageTabulaire(base)).toBeNull();
    expect(detecterCollageTabulaire(unDePlus)).toEqual({
      separateur: "\t",
      lignes: 5,
      colonnes: 3,
    });
  });

  // Bug attrapé : un collage court (3 lignes) ou de 4 longues lignes (< 5 lignes) ouvre la boîte
  // à tort au lieu de s'insérer directement.
  it("ignore un collage court de trois lignes et un tableau de quatre lignes même long", async () => {
    const { detecterCollageTabulaire } = await charger();
    const troisLignes = tableau(3, "\t");
    // Trois lignes de données de 1416 caractères et l'en-tête : 4264 caractères, sur 4 lignes.
    const quatreLonguesLignes = tableau(4, "\t", "\n", "x".repeat(1400));

    expect(quatreLonguesLignes.length).toBeGreaterThan(4000);
    expect(detecterCollageTabulaire(troisLignes)).toBeNull();
    expect(detecterCollageTabulaire(quatreLonguesLignes)).toBeNull();
  });

  // Bug attrapé : de la prose longue (> 4000 car) sans séparateur ou avec des virgules en nombre
  // variable par ligne est prise à tort pour un tableau.
  it("ignore un long texte de prose sans forme tabulaire", async () => {
    const { detecterCollageTabulaire } = await charger();
    const proseSansSeparateur = Array.from(
      { length: 120 },
      (_, i) => `Paragraphe ${i} qui explique le contexte des ventes sans aucune colonne.`,
    ).join("\n");
    const proseAvecVirgulesVariables = Array.from({ length: 120 }, (_, i) =>
      i % 2 === 0
        ? `Ligne ${i}, avec une virgule seulement.`
        : `Ligne ${i}, avec, deux, virgules, en plus.`,
    ).join("\n");

    expect(proseSansSeparateur.length).toBeGreaterThan(4000);
    expect(proseAvecVirgulesVariables.length).toBeGreaterThan(4000);
    expect(detecterCollageTabulaire(proseSansSeparateur)).toBeNull();
    expect(detecterCollageTabulaire(proseAvecVirgulesVariables)).toBeNull();
  });

  // Cas « ne sait pas » : chaîne vide ou espaces seuls.
  it("ignore un texte vide ou d'espaces", async () => {
    const { detecterCollageTabulaire } = await charger();

    expect(detecterCollageTabulaire("")).toBeNull();
    expect(detecterCollageTabulaire("   \n\t\n  ")).toBeNull();
  });
});

describe("contrôleur de la boîte de collage tabulaire", () => {
  // Bug attrapé : un collage de 200 lignes tabulées s'insère quand même dans la saisie, ou
  // « Coller quand même » ne l'insère pas ou l'insère deux fois.
  it("un collage de 200 lignes ouvre la boîte sans rien insérer, puis « Coller quand même » l'insère", async () => {
    const { creerControleurCollage } = await charger();
    const inserer = vi.fn();
    const enregistrerSource = vi.fn();
    const controleur = creerControleurCollage({ inserer, enregistrerSource });
    const texte = tableau(200, "\t");

    const retour = controleur.coller(texte);

    expect(retour).toEqual({ intercepte: true });
    expect(inserer).not.toHaveBeenCalled();
    expect(enregistrerSource).not.toHaveBeenCalled();
    expect(controleur.enAttente()).toMatchObject({
      texte,
      separateur: "\t",
      lignes: 200,
      colonnes: 3,
    });

    controleur.collerQuandMeme();
    controleur.collerQuandMeme();

    expect(inserer).toHaveBeenCalledTimes(1);
    expect(inserer).toHaveBeenCalledWith(texte);
    expect(controleur.enAttente()).toBeNull();
  });

  // Bug attrapé : « Annuler » insère quand même le texte ou laisse la boîte ouverte.
  it("« Annuler » ferme la boîte sans rien insérer ni enregistrer", async () => {
    const { creerControleurCollage } = await charger();
    const inserer = vi.fn();
    const enregistrerSource = vi.fn();
    const controleur = creerControleurCollage({ inserer, enregistrerSource });

    controleur.coller(tableau(200, ";"));
    controleur.annuler();

    expect(inserer).not.toHaveBeenCalled();
    expect(enregistrerSource).not.toHaveBeenCalled();
    expect(controleur.enAttente()).toBeNull();
  });

  // Bug attrapé : un collage court de 3 lignes ouvre la boîte au lieu de s'insérer directement.
  it("un collage de trois lignes s'insère directement sans ouvrir la boîte", async () => {
    const { creerControleurCollage } = await charger();
    const inserer = vi.fn();
    const enregistrerSource = vi.fn();
    const controleur = creerControleurCollage({ inserer, enregistrerSource });
    const court = tableau(3, "\t");

    const retour = controleur.coller(court);

    expect(retour).toEqual({ intercepte: false });
    expect(inserer).toHaveBeenCalledTimes(1);
    expect(inserer).toHaveBeenCalledWith(court);
    expect(controleur.enAttente()).toBeNull();
  });

  // Bug attrapé : « Enregistrer comme source » oublie l'extension `.csv`, accepte un nom vide,
  // insère le tableau dans la saisie en plus d'enregistrer, ou ne convertit pas les tabulations.
  it("« Enregistrer comme source » refuse un nom vide, sinon convertit en CSV et n'insère rien", async () => {
    const { creerControleurCollage } = await charger();
    const inserer = vi.fn();
    const enregistrerSource = vi.fn();
    const controleur = creerControleurCollage({ inserer, enregistrerSource });
    controleur.coller(tableau(200, "\t"));

    expect(await controleur.enregistrerCommeSource("   ")).toBe(false);
    expect(enregistrerSource).not.toHaveBeenCalled();
    expect(controleur.enAttente()).not.toBeNull();

    expect(await controleur.enregistrerCommeSource("ventes_q1")).toBe(true);
    expect(inserer).not.toHaveBeenCalled();
    expect(enregistrerSource).toHaveBeenCalledTimes(1);
    const [nomFichier, csv] = enregistrerSource.mock.calls[0] as [string, string];
    expect(nomFichier).toBe("ventes_q1.csv");
    expect(csv.split("\n")[0]).toBe("ville,mois,ca");
    expect(csv).not.toContain("\t");
    expect(controleur.enAttente()).toBeNull();
  });
});

describe("versCsvSource et enregistrerCollageCommeSource", () => {
  // Bug attrapé : une cellule contenant une virgule ou des guillemets dans un collage tabulé
  // décale les colonnes du CSV produit.
  it("convertit en CSV et protège les cellules contenant une virgule ou un guillemet", async () => {
    const { versCsvSource } = await charger();
    const brut = 'libelle\tmontant\r\n"Nord, Est"\t120\r\nParis, Centre\t300\r\n';

    const csv = versCsvSource(brut, "\t");
    const lignes = csv.trim().split("\n");

    expect(lignes[0]).toBe("libelle,montant");
    expect(lignes[2]).toBe('"Paris, Centre",300');
  });

  // Bug attrapé : l'enregistrement du collage n'appelle pas l'action `ajouter_source` du graphe
  // `projet` avec un fichier `.csv` valide.
  it("envoie le CSV à l'action ajouter_source du graphe projet", async () => {
    const { enregistrerCollageCommeSource } = await charger();
    const wait = vi.fn().mockResolvedValueOnce({ ok: true, erreur: null, resultat: PROFIL_OK });
    projets.definirClient({ runs: { wait } });

    await enregistrerCollageCommeSource("ventes", "ventes_q1", tableau(10, "\t"), "\t");

    expect(wait).toHaveBeenCalledTimes(1);
    const entree = (
      wait.mock.calls[0]?.[2] as {
        input: { action: string; projet: string; nom_fichier: string; contenu_b64: string };
      }
    ).input;
    expect(entree.action).toBe("ajouter_source");
    expect(entree.projet).toBe("ventes");
    expect(entree.nom_fichier).toBe("ventes_q1.csv");
    const decode = Buffer.from(entree.contenu_b64, "base64").toString("utf-8");
    expect(decode.split("\n")[0]).toBe("ville,mois,ca");
  });
});
