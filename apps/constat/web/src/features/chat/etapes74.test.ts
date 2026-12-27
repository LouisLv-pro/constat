import { describe, expect, it } from "vitest";

// Spec 74, « Chat (spec 09) » : les avertissements d'une étape viennent de `artifact` du message
// d'outil, classés ; seule une réserve (`demontre`) garde l'étape dépliée et propose « Voir
// l'avertissement ».
//
// Forme fixée par ces tests (la spec ne la nomme pas) :
// - `AvertissementClasse` : `{ code, classe, phrase, detail? }`, tel que `interroger` le pose dans
//   `artifact.avertissements` ; `classe` : "demontre" | "hypothese" | "contexte" | "consigne" ;
// - `etapeDeAppel(appel, message?)` (`features/chat/etapes.ts`) : `message` est le message d'outil
//   du fil (type `Message` du SDK, qui déclare `artifact`) ; `avertissements` de l'étape = la liste
//   `artifact.avertissements` telle quelle, `[]` sans `artifact` (le texte n'est plus relu) ;
// - `organiserEtapes` : une étape réussie n'échappe au résumé que si une de ses entrées est
//   `demontre` ;
// - `etatDesEtapes(etapes, supportAVerifier)` (`features/chat/suggestions.ts`) :
//   `requeteAvecAvertissement` vrai seulement si la dernière requête réussie porte une réserve.
// Chargé à l'exécution : tant que la forme manque, chaque test échoue, pas la compilation.

type Classe = "demontre" | "hypothese" | "contexte" | "consigne";
interface AvertissementClasse {
  code: string;
  classe: Classe;
  phrase: string;
  detail?: string;
}
interface EtapeLue {
  id: string;
  nom: string;
  etat: "en-cours" | "reussi" | "refuse";
  motif?: string | null;
  avertissements?: AvertissementClasse[];
}
type Element =
  { type: "etape"; etape: EtapeLue } | { type: "resume"; libelle: string; etapes: EtapeLue[] };
interface AppelOutil {
  callId: string;
  name: string;
  status: string;
  output: unknown;
  error?: string;
}
interface MessageOutil {
  type: "tool";
  tool_call_id: string;
  content: string;
  status?: "success" | "error";
  artifact?: unknown;
}
interface ModuleEtapes {
  organiserEtapes: (
    etapes: EtapeLue[],
    options: { tourFini: boolean; affichage: "resumer" | "tout" },
  ) => Element[];
  etapeDeAppel: (appel: AppelOutil, message?: MessageOutil | null) => EtapeLue;
}
interface ModuleSuggestions {
  etatDesEtapes: (
    etapes: readonly {
      nom: string;
      etat: EtapeLue["etat"];
      avertissements?: AvertissementClasse[];
    }[],
    supportAVerifier: boolean,
  ) => { requeteAvecAvertissement: boolean };
}

const ETAPES = "./etapes";
const SUGGESTIONS = "./suggestions";
const charger = async () => (await import(/* @vite-ignore */ ETAPES)) as ModuleEtapes;
const chargerSuggestions = async () =>
  (await import(/* @vite-ignore */ SUGGESTIONS)) as ModuleSuggestions;

const RESERVE: AvertissementClasse = {
  code: "JOINTURE_DEMULTIPLIE",
  classe: "demontre",
  phrase: "Une jointure répète des lignes : une somme peut être gonflée.",
  detail: "la jointure ventes.id = livraisons.vente_id répète des lignes de ventes",
};
const HYPOTHESE: AvertissementClasse = {
  code: "MOYENNE_SANS_EFFECTIF",
  classe: "hypothese",
  phrase: "Une moyenne est rendue sans son effectif.",
  detail: "ca_moyen : moyenne sans effectif",
};
const ECLAIRAGE: AvertissementClasse = {
  code: "SAISONNALITE",
  classe: "contexte",
  phrase: "Même mois de l'an passé, pour comparer.",
  detail: "mars 2025 : 400",
};

// Texte rendu au modèle, inchangé par la spec : il porte toujours le bloc « À vérifier : ».
const TEXTE = "Résultat : 3 lignes.\n\nÀ vérifier :\n- la jointure ventes.id = livraisons.vente_id";

const appel = (callId = "c1"): AppelOutil => ({
  callId,
  name: "interroger",
  status: "finished",
  output: TEXTE,
});
const message = (artifact?: unknown, callId = "c1"): MessageOutil => ({
  type: "tool",
  tool_call_id: callId,
  content: TEXTE,
  status: "success",
  ...(artifact === undefined ? {} : { artifact }),
});
const requete = (id: string, avertissements: AvertissementClasse[] = []): EtapeLue => ({
  id,
  nom: "interroger",
  etat: "reussi",
  avertissements,
});
const FINI = { tourFini: true, affichage: "resumer" as const };

describe("etapeDeAppel, lecture de artifact", () => {
  // Bug attrapé : l'interface relit encore le texte rendu au modèle (codes, consignes, hypothèses
  // mêlés) au lieu des avertissements classés de l'artefact.
  it("rend les avertissements classés de artifact, dans leur ordre", async () => {
    const { etapeDeAppel } = await charger();
    const avertissements = [HYPOTHESE, RESERVE, ECLAIRAGE];

    const lue = etapeDeAppel(appel(), message({ avertissements }));

    expect(lue.etat).toBe("reussi");
    expect(lue.avertissements).toEqual(avertissements);
  });

  // Bug attrapé : un fil d'avant la spec (message sans artifact) affiche encore les lignes du bloc
  // « À vérifier : » relues dans le texte.
  it("sans artifact, aucun avertissement, même si le texte porte un bloc « À vérifier »", async () => {
    const { etapeDeAppel } = await charger();

    expect(etapeDeAppel(appel(), message()).avertissements ?? []).toEqual([]);
    expect(etapeDeAppel(appel(), null).avertissements ?? []).toEqual([]);
    expect(etapeDeAppel(appel(), message({})).avertissements ?? []).toEqual([]);
  });
});

describe("organiserEtapes, repli selon la classe", () => {
  // Bug attrapé : une vraie jointure qui démultiplie est repliée avec les étapes sans souci.
  it("garde dépliée une étape réussie qui porte une réserve", async () => {
    const { organiserEtapes } = await charger();
    const alerte = requete("w", [HYPOTHESE, RESERVE]);
    const etapes = [requete("a"), requete("b"), alerte];

    expect(organiserEtapes(etapes, FINI)).toEqual([
      { type: "resume", libelle: "2 requêtes", etapes: [etapes[0], etapes[1]] },
      { type: "etape", etape: alerte },
    ]);
  });

  // Bug attrapé : une simple hypothèse (faux positif connu) garde l'étape dépliée, ce que les
  // utilisateurs ont signalé.
  it("replie une étape qui ne porte qu'une hypothèse", async () => {
    const { organiserEtapes } = await charger();
    const etapes = [requete("a"), requete("h", [HYPOTHESE])];

    expect(organiserEtapes(etapes, FINI)).toEqual([
      { type: "resume", libelle: "2 requêtes", etapes },
    ]);
  });

  // Bug attrapé : un éclairage (information neutre) empêche le repli.
  it("replie une étape qui ne porte qu'un éclairage, ou éclairage et hypothèse", async () => {
    const { organiserEtapes } = await charger();
    const etapes = [requete("e", [ECLAIRAGE]), requete("m", [ECLAIRAGE, HYPOTHESE])];

    expect(organiserEtapes(etapes, FINI)).toEqual([
      { type: "resume", libelle: "2 requêtes", etapes },
    ]);
  });
});

describe("etatDesEtapes, « Voir l'avertissement »", () => {
  // Bug attrapé : « Voir l'avertissement » proposé pour une hypothèse ou un éclairage.
  it("ne propose « Voir l'avertissement » qu'après une réserve", async () => {
    const { etatDesEtapes } = await chargerSuggestions();
    const reussie = (avertissements: AvertissementClasse[]) => ({
      nom: "interroger",
      etat: "reussi" as const,
      avertissements,
    });

    expect(etatDesEtapes([reussie([RESERVE])], false).requeteAvecAvertissement).toBe(true);
    expect(etatDesEtapes([reussie([HYPOTHESE])], false).requeteAvecAvertissement).toBe(false);
    expect(etatDesEtapes([reussie([ECLAIRAGE])], false).requeteAvecAvertissement).toBe(false);
    expect(
      etatDesEtapes([reussie([RESERVE]), reussie([HYPOTHESE, ECLAIRAGE])], false)
        .requeteAvecAvertissement,
    ).toBe(false);
  });
});
