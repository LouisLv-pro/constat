import { describe, expect, it } from "vitest";

// Spec 09, « File de messages » : la file est gérée par des fonctions pures (jamais modifiée en
// place : chaque fonction rend une nouvelle liste).
// Spec 91 : une entrée de la file est `{ texte, pieces }` ; les pièces, déjà déposées, suivent leur
// message. `aiguillerEnvoi` les reçoit en troisième argument (aucune par défaut).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/file.ts` :
// - `MAX_FILE` : 5 ;
// - `aiguillerEnvoi(etat, texte, pieces?)` avec `etat = { tourEnCours, file }` rend l'une de :
//   `{ action: "envoyer" }` (le message part tout de suite, la file ne change pas),
//   `{ action: "mettre-en-file", file }` (la file suivante, message ajouté à la fin),
//   `{ action: "refuser", phrase }` (file pleine : texte non vide pour l'utilisateur),
//   `{ action: "ignorer" }` (texte vide ou d'espaces) ;
// - `modifierDansLaFile(file, index, texte)` et `supprimerDeLaFile(file, index)` rendent la file ;
// - `prochainEnvoi(file, etat)` avec `etat = { tourEnCours, validationEnAttente, erreur, arrete }`
//   rend `{ message, file }` (le premier message, et le reste) ou `null` (rien ne part).
//   Le bouton « Envoyer la file » l'appelle avec les quatre drapeaux à `false` : une file
//   retenue par une erreur ou un arrêt part alors, un message à la fois.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface PieceJointe {
  nature: "source" | "document";
  id: string;
  nom: string;
}
interface EntreeFile {
  texte: string;
  pieces: PieceJointe[];
}
interface EtatEnvoi {
  tourEnCours: boolean;
  file: readonly EntreeFile[];
}
type Aiguillage =
  | { action: "envoyer" }
  | { action: "mettre-en-file"; file: EntreeFile[] }
  | { action: "refuser"; phrase: string }
  | { action: "ignorer" };
interface EtatTour {
  tourEnCours: boolean;
  validationEnAttente: boolean;
  erreur: boolean;
  arrete: boolean;
}
interface ModuleFile {
  MAX_FILE: number;
  aiguillerEnvoi: (etat: EtatEnvoi, texte: string, pieces?: PieceJointe[]) => Aiguillage;
  modifierDansLaFile: (file: readonly EntreeFile[], index: number, texte: string) => EntreeFile[];
  supprimerDeLaFile: (file: readonly EntreeFile[], index: number) => EntreeFile[];
  prochainEnvoi: (
    file: readonly EntreeFile[],
    etat: EtatTour,
  ) => { message: EntreeFile; file: EntreeFile[] } | null;
}

const CHEMIN = "./file";

async function charger(): Promise<ModuleFile> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleFile;
}

const VENTES: PieceJointe = { nature: "source", id: "ventes", nom: "ventes.csv" };

/** Une entrée de la file, sans pièce par défaut. */
const entree = (texte: string, ...pieces: PieceJointe[]): EntreeFile => ({ texte, pieces });

const libre: EtatTour = {
  tourEnCours: false,
  validationEnAttente: false,
  erreur: false,
  arrete: false,
};

describe("MAX_FILE", () => {
  // Bug attrapé : la file n'est pas bornée, ou borne autre que celle de la spec.
  it("vaut 5", async () => {
    const { MAX_FILE } = await charger();

    expect(MAX_FILE).toBe(5);
  });
});

describe("aiguillerEnvoi", () => {
  // Bug attrapé : un message envoyé hors tour passe par la file et attend pour rien.
  it("envoie tout de suite quand aucun tour n'est en cours", async () => {
    const { aiguillerEnvoi } = await charger();

    expect(aiguillerEnvoi({ tourEnCours: false, file: [] }, "plutôt par trimestre")).toEqual({
      action: "envoyer",
    });
  });

  // Bug attrapé : « Envoyer » est inactif pendant un tour, ou le message est perdu.
  it("pendant un tour met le message à la fin de la file", async () => {
    const { aiguillerEnvoi } = await charger();

    expect(aiguillerEnvoi({ tourEnCours: true, file: [entree("un")] }, "deux")).toEqual({
      action: "mettre-en-file",
      file: [entree("un"), entree("deux")],
    });
  });

  // Spec 91. Bug attrapé : la file ne garde que le texte, le fichier est déposé mais plus cité.
  it("met en file le message avec ses pièces", async () => {
    const { aiguillerEnvoi } = await charger();

    expect(aiguillerEnvoi({ tourEnCours: true, file: [] }, "un", [VENTES])).toEqual({
      action: "mettre-en-file",
      file: [entree("un", VENTES)],
    });
  });

  // Bug attrapé : la file est modifiée en place (l'état React ne se rafraîchit pas).
  it("ne modifie pas la file reçue", async () => {
    const { aiguillerEnvoi } = await charger();
    const file = [entree("un")];

    aiguillerEnvoi({ tourEnCours: true, file }, "deux");

    expect(file).toEqual([entree("un")]);
  });

  // Bug attrapé : la file accepte un sixième message.
  it("refuse le message au-delà de MAX_FILE, avec une phrase", async () => {
    const { aiguillerEnvoi, MAX_FILE } = await charger();
    const pleine = Array.from({ length: MAX_FILE }, (_, i) => entree(`message ${i}`));

    const sortie = aiguillerEnvoi({ tourEnCours: true, file: pleine }, "de trop");

    expect(sortie.action).toBe("refuser");
    if (sortie.action === "refuser") {
      expect(sortie.phrase.trim()).not.toBe("");
      expect(sortie.phrase).toContain(String(MAX_FILE));
    }
  });

  // Bug attrapé : le dernier message admis (le cinquième) est refusé par une erreur de borne.
  it("accepte le message qui remplit la file", async () => {
    const { aiguillerEnvoi, MAX_FILE } = await charger();
    const presque = Array.from({ length: MAX_FILE - 1 }, (_, i) => entree(`message ${i}`));

    const sortie = aiguillerEnvoi({ tourEnCours: true, file: presque }, "le dernier");

    expect(sortie).toEqual({ action: "mettre-en-file", file: [...presque, entree("le dernier")] });
  });

  // Bug attrapé : un message vide entre dans la file et part comme un tour vide.
  it("ignore un texte vide ou d'espaces, en tour comme hors tour", async () => {
    const { aiguillerEnvoi } = await charger();

    expect(aiguillerEnvoi({ tourEnCours: true, file: [] }, "   ")).toEqual({ action: "ignorer" });
    expect(aiguillerEnvoi({ tourEnCours: false, file: [] }, "")).toEqual({ action: "ignorer" });
  });
});

describe("modifier et supprimer dans la file", () => {
  // Bug attrapé : la modification change un autre message, ajoute au lieu de remplacer, ou
  // (spec 91) perd les pièces du message en changeant son texte.
  it("modifie le texte du message visé, garde ses pièces et laisse les autres", async () => {
    const { modifierDansLaFile } = await charger();
    const file = [entree("un"), entree("deux", VENTES), entree("trois")];

    expect(modifierDansLaFile(file, 1, "deux bis")).toEqual([
      entree("un"),
      entree("deux bis", VENTES),
      entree("trois"),
    ]);
  });

  // Bug attrapé : la suppression retire le dernier message au lieu de celui visé.
  it("supprime le message visé et garde l'ordre des autres", async () => {
    const { supprimerDeLaFile } = await charger();

    expect(supprimerDeLaFile([entree("un"), entree("deux"), entree("trois")], 0)).toEqual([
      entree("deux"),
      entree("trois"),
    ]);
  });

  // Bug attrapé : un index hors de la file lève une exception (double clic sur « supprimer »).
  it("ne change rien pour un index hors de la file", async () => {
    const { supprimerDeLaFile, modifierDansLaFile } = await charger();

    expect(supprimerDeLaFile([entree("un")], 4)).toEqual([entree("un")]);
    expect(modifierDansLaFile([entree("un")], 4, "x")).toEqual([entree("un")]);
  });
});

describe("prochainEnvoi", () => {
  // Bug attrapé : la file part dans le désordre, ou tous les messages d'un coup.
  it("à la fin du tour envoie le premier message, puis les suivants un par tour", async () => {
    const { prochainEnvoi } = await charger();

    const file = [entree("un"), entree("deux", VENTES), entree("trois")];
    const premier = prochainEnvoi(file, libre);
    expect(premier).toEqual({ message: file[0], file: file.slice(1) });
    const second = prochainEnvoi(premier?.file ?? [], libre);
    expect(second).toEqual({ message: entree("deux", VENTES), file: [entree("trois")] });
  });

  // Bug attrapé : un message part pendant le tour en cours (le tour se chevauche).
  it("ne part pas pendant un tour", async () => {
    const { prochainEnvoi } = await charger();

    expect(prochainEnvoi([entree("un")], { ...libre, tourEnCours: true })).toBeNull();
  });

  // Bug attrapé : un message part pendant que `memoriser` attend la décision de l'utilisateur.
  it("est retenue par une validation en attente", async () => {
    const { prochainEnvoi } = await charger();

    expect(prochainEnvoi([entree("un")], { ...libre, validationEnAttente: true })).toBeNull();
  });

  // Bug attrapé : « Arrêter » vide la file, ou la fait partir aussitôt (l'arrêt est annulé).
  it("après « Arrêter » garde la file sans l'envoyer", async () => {
    const { prochainEnvoi } = await charger();

    expect(prochainEnvoi([entree("un"), entree("deux")], { ...libre, arrete: true })).toBeNull();
  });

  // Bug attrapé : après une erreur du tour, la file part toute seule (et échoue en boucle).
  it("après une erreur garde la file sans l'envoyer", async () => {
    const { prochainEnvoi } = await charger();

    expect(prochainEnvoi([entree("un")], { ...libre, erreur: true })).toBeNull();
  });

  // Bug attrapé : une file vide « envoie » un message vide.
  it("rend null pour une file vide", async () => {
    const { prochainEnvoi } = await charger();

    expect(prochainEnvoi([], libre)).toBeNull();
  });
});
