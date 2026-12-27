import { afterEach, describe, expect, it, vi } from "vitest";
import * as projets from "@/lib/projets";

// Spec 49, « Dépôt partout » :
// - glisser un fichier au-dessus de la fenêtre affiche un voile sur toute la zone selon le fichier
//   et l'endroit :
//   - sur l'accueil : « Créer un projet avec ce fichier » (spec 45, fichiers de données) ;
//   - dans un projet, fichier de données (`.csv`, `.tsv`, `.xlsx`, `.parquet`) ou document
//     (`.md`, `.txt`, `.pdf`, `.pptx`, `.docx`) : « Joindre au message » (spec 91, qui remplace
//     « Déposer comme source » et « Ajouter à la base de connaissances » ; `classerFichierDepot`
//     garde ces deux libellés pour le sélecteur de la palette et de l'état vide) ;
//   - autre extension : « Format non pris en charge », rien n'est déposé ;
// - un fichier lâché n'est jamais envoyé au modèle comme pièce jointe : il passe par
//   `ajouter_source` ou `ajouter_document` ;
// - le compte rendu par fichier est celui de la spec 22 (ajouté ou raison du refus), suivi du
//   compte rendu de dépôt de la spec 27 ;
// - un dépôt pendant un tour est permis.
//
// Forme fixée par ces tests (module pur `lib/depotPartout.ts`) :
// - `EXTENSIONS_SOURCES` : `[".csv", ".tsv", ".xlsx", ".parquet"]` ;
// - `EXTENSIONS_DOCUMENTS` : `[".md", ".txt", ".pdf", ".pptx", ".docx"]` ;
// - `classerFichierDepot(nomFichier, endroit)` où `endroit` vaut `"accueil" | "projet"` ->
//   `{ action: "creer_projet" | "source" | "document" | "refuser", libelle: string, accepte: boolean }` ;
// - `decrireVoileDepot(nomsFichiers, endroit)` -> `{ libelle: string, accepte: boolean }` ;
// - `deposerFichiersPartout(projet, fichiers, options?)` (`options?: { tourEnCours?: boolean }`) ->
//   `Promise<ResultatDepotPartout>` : `{ comptes, piecesJointes: [] }` où chaque compte porte
//   `{ fichier, destination: "source" | "document" | "refuse", ajoute, message, table?,
//   compteRendu?, feuilles? }`. Passe par `lib/projets.ts` (`ajouterSource`, `ajouterDocument`).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type EndroitDepot = "accueil" | "projet";
type ActionDepot = "creer_projet" | "source" | "document" | "refuser";
type DestinationDepot = "source" | "document" | "refuse";

interface ClassementFichier {
  action: ActionDepot;
  libelle: string;
  accepte: boolean;
}

interface EtatVoileDepot {
  libelle: string;
  accepte: boolean;
}

interface CompteRenduDepotPartout {
  fichier: string;
  destination: DestinationDepot;
  ajoute: boolean;
  message: string;
  table?: string;
  compteRendu?: projets.CompteRenduQualite;
  feuilles?: projets.FeuilleClasseur[];
}

interface ResultatDepotPartout {
  comptes: CompteRenduDepotPartout[];
  piecesJointes: readonly never[];
}

interface ModuleDepotPartout {
  EXTENSIONS_SOURCES: readonly string[];
  EXTENSIONS_DOCUMENTS: readonly string[];
  classerFichierDepot: (nomFichier: string, endroit: EndroitDepot) => ClassementFichier;
  decrireVoileDepot: (nomsFichiers: readonly string[], endroit: EndroitDepot) => EtatVoileDepot;
  deposerFichiersPartout: (
    projet: string,
    fichiers: readonly File[],
    options?: { tourEnCours?: boolean },
  ) => Promise<ResultatDepotPartout>;
}

const CHEMIN = "./depotPartout";

async function charger(): Promise<ModuleDepotPartout> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleDepotPartout;
}

function fichier(nom: string, contenu = "ville,ca\nParis,420\n"): File {
  return new File([contenu], nom);
}

function clientSimule(...sorties: unknown[]) {
  const wait = vi.fn();
  for (const sortie of sorties) wait.mockResolvedValueOnce(sortie);
  projets.definirClient({ runs: { wait } });
  return wait;
}

function appelsGraphe(wait: ReturnType<typeof vi.fn>): { action: string; nom_fichier: string }[] {
  return wait.mock.calls.map((appel) => {
    const input = (appel[2] as { input: { action: string; nom_fichier: string } }).input;
    return { action: input.action, nom_fichier: input.nom_fichier };
  });
}

const COMPTE_RENDU_27: projets.CompteRenduQualite = {
  derive: {
    etat: "faite",
    constats: [{ type: "lignes", colonne: null, avant: 10, apres: 15, detail: "+50 % de lignes" }],
  },
  qualite: {
    etat: "faite",
    resultats: [{ id: 1, etat: "ok", constate: "0 manquant" }],
    retires: [],
  },
};

const OK_SOURCE = {
  ok: true,
  erreur: null,
  resultat: {
    table: "ventes",
    fichier: "ventes.csv",
    lignes: 15,
    colonnes: [],
    compte_rendu: COMPTE_RENDU_27,
  },
};

const OK_DOCUMENT = {
  ok: true,
  erreur: null,
  resultat: {
    id: "note-q1",
    type: "pdf",
    titre: "Note Q1",
    description: "",
    etiquettes: [],
    tables: [],
    statut: "stable",
    perime: false,
    taille_texte: 120,
  },
};

afterEach(() => projets.definirClient(undefined));

describe("voile de dépôt selon l'extension et l'endroit", () => {
  // Bug attrapé : le voile affiche le mauvais texte ou confond accueil et projet pour un fichier
  // de données, ou oublie une des quatre extensions de la spec 21.
  it.each(["ventes.csv", "ventes.tsv", "ventes.xlsx", "ventes.parquet", "VENTES.XLSX"])(
    "dit « Créer un projet avec ce fichier » sur l'accueil et « Joindre au message » dans un projet pour %s",
    async (nom) => {
      const { classerFichierDepot, decrireVoileDepot } = await charger();

      expect(classerFichierDepot(nom, "accueil")).toEqual({
        action: "creer_projet",
        libelle: "Créer un projet avec ce fichier",
        accepte: true,
      });
      expect(decrireVoileDepot([nom], "accueil")).toEqual({
        libelle: "Créer un projet avec ce fichier",
        accepte: true,
      });

      expect(classerFichierDepot(nom, "projet")).toEqual({
        action: "source",
        libelle: "Déposer comme source",
        accepte: true,
      });
      expect(decrireVoileDepot([nom], "projet")).toEqual({
        libelle: "Joindre au message",
        accepte: true,
      });
    },
  );

  // Bug attrapé : un document glissé dans un projet est envoyé vers les sources ou refusé, ou
  // l'extension en majuscules n'est pas reconnue.
  it.each(["notes.md", "bilan.txt", "rapport.pdf", "slides.pptx", "memo.docx", "RAPPORT.PDF"])(
    "classe le document %s en base de connaissances et dit « Joindre au message » dans un projet",
    async (nom) => {
      const { classerFichierDepot, decrireVoileDepot } = await charger();

      expect(classerFichierDepot(nom, "projet")).toEqual({
        action: "document",
        libelle: "Ajouter à la base de connaissances",
        accepte: true,
      });
      expect(decrireVoileDepot([nom], "projet")).toEqual({
        libelle: "Joindre au message",
        accepte: true,
      });
    },
  );

  // Bug attrapé : une extension inconnue (`.zip`, `.png`, `.xls`, sans extension) affiche un
  // voile d'acceptation au lieu de « Format non pris en charge ».
  it.each(["archive.zip", "capture.png", "ancien.xls", "config.json", "sans_extension"])(
    "affiche « Format non pris en charge » pour %s, dans un projet comme sur l'accueil",
    async (nom) => {
      const { classerFichierDepot, decrireVoileDepot } = await charger();

      for (const endroit of ["projet", "accueil"] as const) {
        expect(classerFichierDepot(nom, endroit)).toEqual({
          action: "refuser",
          libelle: "Format non pris en charge",
          accepte: false,
        });
        expect(decrireVoileDepot([nom], endroit)).toEqual({
          libelle: "Format non pris en charge",
          accepte: false,
        });
      }
    },
  );

  // Bug attrapé : un document (`.pdf`, `.md`) glissé sur l'accueil promet de créer un projet
  // alors que `creer_depuis_fichier` (spec 45) n'accepte que les fichiers de données.
  it.each(["rapport.pdf", "notes.md"])(
    "affiche « Format non pris en charge » pour le document %s sur l'accueil",
    async (nom) => {
      const { classerFichierDepot } = await charger();

      expect(classerFichierDepot(nom, "accueil")).toEqual({
        action: "refuser",
        libelle: "Format non pris en charge",
        accepte: false,
      });
    },
  );

  // Cas « ne sait pas » : pendant `dragover`, certains navigateurs masquent le nom du fichier.
  // Bug attrapé : le voile dit « Format non pris en charge » avant même de connaître le nom.
  it("reste accueillant quand le navigateur ne donne pas encore le nom du fichier au survol", async () => {
    const { decrireVoileDepot } = await charger();

    const sansNom = decrireVoileDepot([], "projet");
    const nomVide = decrireVoileDepot([""], "projet");

    expect(sansNom.accepte).toBe(true);
    expect(sansNom.libelle).not.toBe("Format non pris en charge");
    expect(nomVide.accepte).toBe(true);
    expect(nomVide.libelle).not.toBe("Format non pris en charge");
  });
});

describe("deposerFichiersPartout : routage vers ajouter_source / ajouter_document, jamais au modèle", () => {
  // Bug attrapé : un fichier de données appelle `ajouter_document`, un document appelle
  // `ajouter_source`, ou une pièce jointe est préparée pour le message au modèle.
  it("appelle ajouter_source pour les données et ajouter_document pour les documents, sans rien joindre au message", async () => {
    const { deposerFichiersPartout } = await charger();
    const wait = clientSimule(OK_SOURCE, OK_DOCUMENT);

    const resultat = await deposerFichiersPartout("ventes", [
      fichier("ventes.xlsx"),
      fichier("note.pdf", "%PDF-1.4"),
    ]);

    expect(appelsGraphe(wait)).toEqual([
      { action: "ajouter_source", nom_fichier: "ventes.xlsx" },
      { action: "ajouter_document", nom_fichier: "note.pdf" },
    ]);
    expect(resultat.piecesJointes).toEqual([]);
    expect(resultat.comptes).toMatchObject([
      {
        fichier: "ventes.xlsx",
        destination: "source",
        ajoute: true,
        message: "ajouté",
        table: "ventes",
        compteRendu: COMPTE_RENDU_27,
      },
      {
        fichier: "note.pdf",
        destination: "document",
        ajoute: true,
        message: "ajouté",
      },
    ]);
  });

  // Bug attrapé : une extension inconnue déclenche quand même un appel réseau `ajouter_source`
  // ou `ajouter_document`, ou empêche les fichiers valides du même dépôt d'être traités.
  it("ne dépose rien pour une extension inconnue et poursuit les fichiers valides suivants", async () => {
    const { deposerFichiersPartout } = await charger();
    const wait = clientSimule(OK_SOURCE);

    const resultat = await deposerFichiersPartout("ventes", [
      fichier("archive.zip", "PK"),
      fichier("ventes.csv"),
    ]);

    expect(appelsGraphe(wait)).toEqual([{ action: "ajouter_source", nom_fichier: "ventes.csv" }]);
    expect(resultat.comptes).toMatchObject([
      {
        fichier: "archive.zip",
        destination: "refuse",
        ajoute: false,
        message: "Format non pris en charge",
      },
      {
        fichier: "ventes.csv",
        destination: "source",
        ajoute: true,
        message: "ajouté",
      },
    ]);
  });

  // Bug attrapé : un fichier seul d'extension inconnue appelle le serveur ou lève une exception.
  it("avec une seule archive .zip, n'appelle rien et ne lève pas", async () => {
    const { deposerFichiersPartout } = await charger();
    const wait = clientSimule();

    const resultat = await deposerFichiersPartout("ventes", [fichier("archive.zip", "PK")]);

    expect(wait).not.toHaveBeenCalled();
    expect(resultat.piecesJointes).toEqual([]);
    expect(resultat.comptes).toEqual([
      {
        fichier: "archive.zip",
        destination: "refuse",
        ajoute: false,
        message: "Format non pris en charge",
      },
    ]);
  });

  // Bug attrapé : le refus serveur du premier fichier arrête le lot au lieu de rendre son motif
  // (spec 22) et de déposer le suivant.
  it("rapporte le motif d'un refus serveur et continue les fichiers suivants", async () => {
    const { deposerFichiersPartout } = await charger();
    const wait = clientSimule(
      { ok: false, erreur: "Document trop volumineux.", resultat: null },
      OK_SOURCE,
    );

    const resultat = await deposerFichiersPartout("ventes", [
      fichier("gros.pdf", "%PDF"),
      fichier("ventes.parquet", "PAR1"),
    ]);

    expect(appelsGraphe(wait)).toEqual([
      { action: "ajouter_document", nom_fichier: "gros.pdf" },
      { action: "ajouter_source", nom_fichier: "ventes.parquet" },
    ]);
    expect(resultat.comptes).toMatchObject([
      {
        fichier: "gros.pdf",
        destination: "document",
        ajoute: false,
        message: "Document trop volumineux.",
      },
      {
        fichier: "ventes.parquet",
        destination: "source",
        ajoute: true,
        message: "ajouté",
      },
    ]);
  });

  // Bug attrapé : le dépôt est bloqué quand un tour de conversation est en cours, alors que la
  // spec 49 permet de déposer pendant un tour (la source entre dans la tête au tour suivant).
  it("permet le dépôt pendant un tour en cours", async () => {
    const { deposerFichiersPartout } = await charger();
    const wait = clientSimule(OK_SOURCE);

    const resultat = await deposerFichiersPartout("ventes", [fichier("ventes.csv")], {
      tourEnCours: true,
    });

    expect(appelsGraphe(wait)).toEqual([{ action: "ajouter_source", nom_fichier: "ventes.csv" }]);
    expect(resultat.comptes[0]?.ajoute).toBe(true);
  });
});
