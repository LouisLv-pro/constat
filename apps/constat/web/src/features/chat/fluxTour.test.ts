import { AIMessage, AIMessageChunk, HumanMessage } from "@langchain/core/messages";
import { describe, expect, it } from "vitest";

// Spec 83, « Flux vivant du tour » : fonctions pures du flux (raisonnement, étapes en préparation,
// progression de `composer_support`, tampon du texte, chronomètre de la ligne d'état).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/fluxTour.ts`, sans
// minuteur : le temps est un argument `maintenant` (millisecondes).
// - `raisonnementDe(message)` : le texte du raisonnement d'un message du modèle, lu dans
//   `additional_kwargs.reasoning_content` (DeepSeek), les blocs `{ type: "reasoning", reasoning }`
//   ou `{ type: "thinking", thinking }` ; `""` s'il n'y en a pas.
// - `reflexionEnCours(message)` : vrai tant que le message n'a que du raisonnement (ni texte, ni
//   appel d'outil, même partiel).
// - `creerChronoReflexion()` : `{ morceau(message, maintenant), dureeMs() }`. La réflexion commence
//   au premier morceau qui porte du raisonnement et finit au premier morceau qui porte du texte ou
//   un appel d'outil ; `dureeMs()` vaut `null` tant qu'elle n'est pas finie, ou sans raisonnement.
// - `libelleReflexionFinie(dureeMs | null)` : « A réfléchi pendant N s », ou « A réfléchi » sans
//   durée (fil rechargé).
// - `appelsEnPreparation(message, assembles)` : les appels dont le nom est arrivé dans le flux
//   (`tool_call_chunks` d'un `AIMessageChunk`, comme les produit le SDK du flux) et qui ne sont pas
//   encore dans les appels assemblés (`{ callId }`) : `{ id, nom, argsPartiels }`, `argsPartiels`
//   étant la chaîne JSON partielle reçue.
// - `progressionComposition(argsPartiels)` : `{ sections, caracteres }`. `sections` compte les
//   sections déjà écrites, c'est-à-dire fermées (`}`) dans le tableau `sections` de premier niveau ;
//   une section en cours d'écriture ne compte pas encore. `caracteres` : la taille écrite. Ne lève
//   jamais, même sur un JSON coupé.
// - `creerTamponTexte()` : `{ recevoir(texteRecu, maintenant), avancer(maintenant), finir() }`.
//   `recevoir` donne le texte reçu en entier (cumulé) ; `avancer` rend le texte à montrer à
//   l'image `maintenant` ; `finir` rend tout le texte reçu (fin du flux) et le montre désormais.
// - `texteChronometre(texte, debut, maintenant)` : « Réflexion · 4 s » (secondes entières écoulées).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface AppelEnPreparation {
  id: string;
  nom: string;
  argsPartiels: string;
}
interface ChronoReflexion {
  morceau: (message: unknown, maintenant: number) => void;
  dureeMs: () => number | null;
}
interface TamponTexte {
  recevoir: (texteRecu: string, maintenant: number) => void;
  avancer: (maintenant: number) => string;
  finir: () => string;
}
interface ModuleFlux {
  raisonnementDe: (message: unknown) => string;
  reflexionEnCours: (message: unknown) => boolean;
  creerChronoReflexion: () => ChronoReflexion;
  libelleReflexionFinie: (dureeMs: number | null) => string;
  appelsEnPreparation: (
    message: unknown,
    assembles: readonly { callId: string }[],
  ) => AppelEnPreparation[];
  progressionComposition: (argsPartiels: string) => { sections: number; caracteres: number };
  creerTamponTexte: () => TamponTexte;
  texteChronometre: (texte: string, debut: number, maintenant: number) => string;
}

const CHEMIN = "./fluxTour";

async function charger(): Promise<ModuleFlux> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleFlux;
}

// Messages tels que le SDK du flux les produit (`assembledToBaseMessage`, contenu en blocs v1).
type Bloc = Record<string, unknown>;

function enCours(blocs: Bloc[]): AIMessageChunk {
  const morceaux = blocs.filter((b) => b.type === "tool_call_chunk");
  return new AIMessageChunk({
    content: blocs as never,
    ...(morceaux.length > 0 ? { tool_call_chunks: morceaux as never } : {}),
  });
}

const reflexion = (texte: string): Bloc => ({ type: "reasoning", reasoning: texte });
const texte = (t: string): Bloc => ({ type: "text", text: t });
const morceauOutil = (id: string, nom: string | undefined, args: string): Bloc => ({
  type: "tool_call_chunk",
  id,
  name: nom,
  args,
  index: 0,
});

describe("raisonnementDe", () => {
  // Bug attrapé : seul le format DeepSeek est lu, le raisonnement des autres fournisseurs reste invisible.
  it("lit le raisonnement dans additional_kwargs.reasoning_content (DeepSeek)", async () => {
    const { raisonnementDe } = await charger();
    const message = new AIMessageChunk({
      content: "",
      additional_kwargs: { reasoning_content: "Je cherche la table des ventes." },
    });
    expect(raisonnementDe(message)).toBe("Je cherche la table des ventes.");
  });

  // Bug attrapé : les blocs v1 du flux (`reasoning`) ignorés : rien ne s'affiche avec le SDK actuel.
  it("lit les blocs reasoning du contenu, sans le texte de la réponse", async () => {
    const { raisonnementDe } = await charger();
    const message = enCours([
      reflexion("Je compare "),
      reflexion("mars et avril."),
      texte("Réponse"),
    ]);
    expect(raisonnementDe(message)).toBe("Je compare mars et avril.");
  });

  // Bug attrapé : les blocs `thinking` (Anthropic) oubliés.
  it("lit les blocs thinking du contenu", async () => {
    const { raisonnementDe } = await charger();
    const message = new AIMessage({
      content: [{ type: "thinking", thinking: "Il faut une jointure." }] as never,
    });
    expect(raisonnementDe(message)).toBe("Il faut une jointure.");
  });

  // Bug attrapé : un message sans raisonnement (Anthropic sans réflexion gardée) affiche un bloc vide.
  it("rend une chaîne vide sans raisonnement", async () => {
    const { raisonnementDe } = await charger();
    expect(raisonnementDe(new AIMessage({ content: "Bonjour" }))).toBe("");
    expect(raisonnementDe(new HumanMessage({ content: "Salut" }))).toBe("");
  });
});

describe("reflexionEnCours", () => {
  // Critère 1. Bug attrapé : le message sans texte ni appel n'est pas reconnu, rien n'est rendu.
  it("est vrai pour un message en cours qui n'a que du raisonnement", async () => {
    const { reflexionEnCours } = await charger();
    expect(reflexionEnCours(enCours([reflexion("Je réfléchis")]))).toBe(true);
  });

  // Critère 2. Bug attrapé : le bloc reste déplié quand le texte commence.
  it("devient faux dès que le texte suit", async () => {
    const { reflexionEnCours } = await charger();
    expect(reflexionEnCours(enCours([reflexion("Je réfléchis"), texte("Voici")]))).toBe(false);
  });

  // Critère 2. Bug attrapé : un appel d'outil encore partiel ne replie pas le bloc.
  it("devient faux dès qu'un appel d'outil, même partiel, suit", async () => {
    const { reflexionEnCours } = await charger();
    const message = enCours([reflexion("Je réfléchis"), morceauOutil("c1", "interroger", '{"sq')]);
    expect(reflexionEnCours(message)).toBe(false);
  });

  // Critère 2. Bug attrapé : seuls les morceaux sont lus ; une fois l'appel assemblé (bloc
  // `tool_call`, plus de `tool_call_chunks`), le bloc « Réflexion » se rouvre pendant l'outil.
  it("est faux quand l'appel d'outil est assemblé", async () => {
    const { reflexionEnCours } = await charger();
    const message = new AIMessage({
      content: [
        reflexion("Je réfléchis"),
        { type: "tool_call", id: "c1", name: "interroger", args: { sql: "select 1" } },
      ] as never,
      tool_calls: [{ id: "c1", name: "interroger", args: { sql: "select 1" }, type: "tool_call" }],
    });
    expect(reflexionEnCours(message)).toBe(false);
  });

  // Critère 1. Bug attrapé : la forme DeepSeek (contenu en chaîne) n'est pas reconnue, ou son texte
  // ne replie pas le bloc.
  it("lit la forme DeepSeek : contenu vide en réflexion, texte qui la clôt", async () => {
    const { reflexionEnCours } = await charger();
    const kwargs = { reasoning_content: "Je cherche." };
    expect(reflexionEnCours(new AIMessageChunk({ content: "", additional_kwargs: kwargs }))).toBe(
      true,
    );
    expect(
      reflexionEnCours(new AIMessageChunk({ content: "Voici", additional_kwargs: kwargs })),
    ).toBe(false);
  });

  // Bug attrapé : un message vide (premier morceau) ouvre un bloc « Réflexion » vide.
  it("est faux sans raisonnement", async () => {
    const { reflexionEnCours } = await charger();
    expect(reflexionEnCours(enCours([]))).toBe(false);
  });
});

describe("creerChronoReflexion", () => {
  // Critère 2. Bug attrapé : durée mesurée depuis l'envoi ou jusqu'à la fin du tour.
  it("mesure du premier morceau de raisonnement au premier morceau de texte", async () => {
    const { creerChronoReflexion } = await charger();
    const chrono = creerChronoReflexion();
    chrono.morceau(enCours([]), 500);
    chrono.morceau(enCours([reflexion("Je")]), 1_000);
    chrono.morceau(enCours([reflexion("Je compare")]), 5_000);
    chrono.morceau(enCours([reflexion("Je compare"), texte("Voici")]), 13_000);
    chrono.morceau(enCours([reflexion("Je compare"), texte("Voici la réponse")]), 20_000);
    expect(chrono.dureeMs()).toBe(12_000);
  });

  // Critère 2. Bug attrapé : un appel d'outil ne clôt pas la réflexion.
  it("clôt la réflexion au premier morceau d'appel d'outil", async () => {
    const { creerChronoReflexion } = await charger();
    const chrono = creerChronoReflexion();
    chrono.morceau(enCours([reflexion("Je")]), 2_000);
    chrono.morceau(enCours([reflexion("Je"), morceauOutil("c1", "interroger", "")]), 9_000);
    expect(chrono.dureeMs()).toBe(7_000);
  });

  // Critère 2. Bug attrapé : l'appel assemblé (sans morceaux) ne clôt pas la réflexion.
  it("clôt la réflexion sur un message à appel d'outil assemblé", async () => {
    const { creerChronoReflexion } = await charger();
    const chrono = creerChronoReflexion();
    chrono.morceau(enCours([reflexion("Je")]), 1_000);
    const assemble = new AIMessage({
      content: [
        reflexion("Je"),
        { type: "tool_call", id: "c1", name: "interroger", args: { sql: "select 1" } },
      ] as never,
      tool_calls: [{ id: "c1", name: "interroger", args: { sql: "select 1" }, type: "tool_call" }],
    });
    chrono.morceau(assemble, 4_000);
    expect(chrono.dureeMs()).toBe(3_000);
  });

  // Bug attrapé : une durée affichée alors que la réflexion continue.
  it("ne donne pas de durée tant que la réflexion continue", async () => {
    const { creerChronoReflexion } = await charger();
    const chrono = creerChronoReflexion();
    chrono.morceau(enCours([reflexion("Je")]), 1_000);
    chrono.morceau(enCours([reflexion("Je compare")]), 5_000);
    expect(chrono.dureeMs()).toBeNull();
  });

  // Bug attrapé : « A réfléchi pendant 0 s » pour un modèle qui n'a pas raisonné.
  it("ne donne pas de durée sans raisonnement", async () => {
    const { creerChronoReflexion } = await charger();
    const chrono = creerChronoReflexion();
    chrono.morceau(enCours([texte("Voici")]), 1_000);
    expect(chrono.dureeMs()).toBeNull();
  });
});

describe("libelleReflexionFinie", () => {
  // Critère 2. Bug attrapé : millisecondes affichées, ou formulation différente de la spec.
  it("dit « A réfléchi pendant 12 s » pour 12 secondes", async () => {
    const { libelleReflexionFinie } = await charger();
    expect(libelleReflexionFinie(12_000)).toBe("A réfléchi pendant 12 s");
    expect(libelleReflexionFinie(12_400)).toBe("A réfléchi pendant 12 s");
  });

  // Spec, « Tour fini ». Bug attrapé : « pendant null s » ou « 0 s » à la reprise d'un fil.
  it("dit « A réfléchi » sans durée pour un fil rechargé", async () => {
    const { libelleReflexionFinie } = await charger();
    expect(libelleReflexionFinie(null)).toBe("A réfléchi");
  });
});

describe("appelsEnPreparation", () => {
  // Critère 3. Bug attrapé : l'étape attend l'appel assemblé, les arguments s'écrivent sans signe.
  it("donne l'appel dès que son nom est arrivé, avec ses arguments partiels", async () => {
    const { appelsEnPreparation } = await charger();
    const message = enCours([morceauOutil("c1", "composer_support", '{"titre":"Bil')]);
    expect(appelsEnPreparation(message, [])).toEqual([
      { id: "c1", nom: "composer_support", argsPartiels: '{"titre":"Bil' },
    ]);
  });

  // Critère 3. Bug attrapé : l'étape apparaît en double (préparation et exécution).
  it("écarte un appel déjà assemblé", async () => {
    const { appelsEnPreparation } = await charger();
    const message = enCours([morceauOutil("c1", "interroger", '{"sql":"select 1"}')]);
    expect(appelsEnPreparation(message, [{ callId: "c1" }])).toEqual([]);
  });

  // Bug attrapé : une étape sans libellé apparaît avant que le nom soit connu.
  it("n'annonce rien tant que le nom de l'outil n'est pas arrivé", async () => {
    const { appelsEnPreparation } = await charger();
    expect(appelsEnPreparation(enCours([morceauOutil("c1", undefined, '{"s')]), [])).toEqual([]);
  });

  // Bug attrapé : lève sur un message sans appel (message humain, texte seul).
  it("rend une liste vide pour un message sans appel", async () => {
    const { appelsEnPreparation } = await charger();
    expect(appelsEnPreparation(enCours([texte("Voici")]), [])).toEqual([]);
    expect(appelsEnPreparation(new HumanMessage({ content: "Salut" }), [])).toEqual([]);
  });
});

// Arguments de `composer_support` : chaque section et chaque diapositive a un `titre`.
const SECTION_1 =
  '{"titre":"Ventes [T1] {bilan}","diapositives":[{"analyse":"ca","titre":"CA par ville","polarite":"neutre"},{"gabarit":"points","titre":"A retenir","points":["a } b"],"polarite":"neutre"}]}';
const SECTION_2 =
  '{"titre":"Marges","diapositives":[{"analyse":"marge","titre":"Marge, \\"brute\\"","polarite":"positive"}]}';
const DEBUT = '{"titre":"Bilan de mars","sous_titre":"sections : toutes","sections":[';
const SECTION_3_COUPEE = '{"titre":"Stocks","diapositives":[{"analyse":"st","titre":"Rupt';

describe("progressionComposition", () => {
  // Critère 4. Bug attrapé : comptage naïf des `"titre"` (diapositives comptées comme sections).
  it("compte les sections fermées dans des arguments coupés", async () => {
    const { progressionComposition } = await charger();
    const args = DEBUT + SECTION_1 + "," + SECTION_2 + "," + SECTION_3_COUPEE;
    expect(progressionComposition(args).sections).toBe(2);
  });

  // Critère 4. Bug attrapé : une section à moitié écrite comptée comme écrite.
  it("ne compte pas la section en cours d'écriture", async () => {
    const { progressionComposition } = await charger();
    expect(progressionComposition(DEBUT + SECTION_3_COUPEE).sections).toBe(0);
    expect(progressionComposition(DEBUT + SECTION_1).sections).toBe(1);
  });

  // Critère 4. Bug attrapé : crochets, accolades ou guillemets échappés dans une valeur faussent
  // la profondeur.
  it("ignore les crochets, accolades et guillemets échappés dans les valeurs", async () => {
    const { progressionComposition } = await charger();
    const args = DEBUT + SECTION_2 + "," + SECTION_1 + "]";
    expect(progressionComposition(args).sections).toBe(2);
  });

  // Critère 4. Bug attrapé : JSON.parse sans garde lève sur un JSON coupé et casse le rendu.
  it("ne lève pas sur un JSON coupé n'importe où", async () => {
    const { progressionComposition } = await charger();
    const complet = DEBUT + SECTION_1 + "," + SECTION_2 + '],"conclusion":["Agir"]}';
    for (let i = 0; i <= complet.length; i++) {
      expect(() => progressionComposition(complet.slice(0, i))).not.toThrow();
    }
    expect(progressionComposition(complet).sections).toBe(2);
  });

  // Critère 4. Bug attrapé : coupure juste après une barre oblique inverse mal gérée.
  it("ne lève pas sur une coupure juste après un caractère d'échappement", async () => {
    const { progressionComposition } = await charger();
    const args = DEBUT + '{"titre":"Marge \\';
    expect(() => progressionComposition(args)).not.toThrow();
    expect(progressionComposition(args).sections).toBe(0);
  });

  // Spec, « sinon la taille écrite ». Bug attrapé : taille absente ou fausse avant la première section.
  it("donne la taille écrite, et zéro section pour une chaîne vide ou invalide", async () => {
    const { progressionComposition } = await charger();
    expect(progressionComposition("")).toEqual({ sections: 0, caracteres: 0 });
    expect(progressionComposition("pas du json")).toEqual({ sections: 0, caracteres: 11 });
    expect(progressionComposition(DEBUT).caracteres).toBe(DEBUT.length);
  });
});

const BLOC_2000 = "abcdefghij".repeat(200);

/** Avance le tampon image par image (16 ms) jusqu'à `fin` ; vérifie à chaque image qu'il ne montre
 * qu'un début du texte reçu et ne recule jamais. Rend les textes montrés, par instant. */
function images(
  tampon: TamponTexte,
  recu: () => string,
  debut: number,
  fin: number,
): Map<number, string> {
  const vus = new Map<number, string>();
  let precedent = "";
  for (let t = debut; t <= fin; t += 16) {
    const montre = tampon.avancer(t);
    expect(recu().startsWith(montre)).toBe(true);
    expect(montre.length).toBeGreaterThanOrEqual(precedent.length);
    precedent = montre;
    vus.set(t, montre);
  }
  return vus;
}

describe("creerTamponTexte", () => {
  // Critère 5. Bug attrapé : tampon qui devance le reçu (texte inventé) ou qui recule.
  it("ne montre jamais plus que le texte reçu, et ne recule pas", async () => {
    const { creerTamponTexte } = await charger();
    const tampon = creerTamponTexte();
    let recu = "Le chiffre d'affaires";
    tampon.recevoir(recu, 0);
    images(tampon, () => recu, 16, 160);
    recu += " de mars progresse de 4 %.";
    tampon.recevoir(recu, 170);
    images(tampon, () => recu, 176, 800);
    expect(tampon.avancer(816)).toBe(recu);
  });

  // Critère 5. Bug attrapé : tampon passe-plat (le bloc apparaît d'un coup, l'à-coup reste).
  it("ne montre pas un gros bloc d'un coup", async () => {
    const { creerTamponTexte } = await charger();
    const tampon = creerTamponTexte();
    tampon.recevoir(BLOC_2000, 0);
    expect(tampon.avancer(16).length).toBeLessThan(2000);
  });

  // Critère 5. Bug attrapé : vitesse fixe trop lente, le texte montré prend du retard.
  it("rattrape un bloc de 2000 caractères en moins de 500 ms", async () => {
    const { creerTamponTexte } = await charger();
    const tampon = creerTamponTexte();
    tampon.recevoir(BLOC_2000, 0);
    const vus = images(tampon, () => BLOC_2000, 16, 496);
    expect(vus.get(496)).toBe(BLOC_2000);
  });

  // Critère 5. Bug attrapé : la vitesse ne s'adapte qu'au premier bloc, pas au retard accumulé.
  it("rattrape aussi un bloc arrivé après du texte déjà montré", async () => {
    const { creerTamponTexte } = await charger();
    const tampon = creerTamponTexte();
    let recu = "Début. ";
    tampon.recevoir(recu, 0);
    images(tampon, () => recu, 16, 496);
    recu += BLOC_2000;
    tampon.recevoir(recu, 1_000);
    const vus = images(tampon, () => recu, 1_008, 1_488);
    expect(vus.get(1_488)).toBe(recu);
  });

  // Critère 5. Bug attrapé : à la fin du flux, la fin du texte s'écrit encore après le pied.
  it("montre tout le texte reçu dès la fin du flux", async () => {
    const { creerTamponTexte } = await charger();
    const tampon = creerTamponTexte();
    tampon.recevoir(BLOC_2000, 0);
    tampon.avancer(16);
    expect(tampon.finir()).toBe(BLOC_2000);
    expect(tampon.avancer(32)).toBe(BLOC_2000);
  });

  // Cas vide. Bug attrapé : lève ou rend `undefined` avant le premier morceau.
  it("rend une chaîne vide avant tout texte reçu", async () => {
    const { creerTamponTexte } = await charger();
    const tampon = creerTamponTexte();
    expect(tampon.avancer(0)).toBe("");
    expect(tampon.finir()).toBe("");
  });
});

describe("texteChronometre", () => {
  // Critère 8. Bug attrapé : millisecondes, arrondi au-dessus, ou format différent de la spec.
  it("ajoute les secondes entières écoulées au texte de la ligne d'état", async () => {
    const { texteChronometre } = await charger();
    expect(texteChronometre("Réflexion", 10_000, 14_200)).toBe("Réflexion · 4 s");
    expect(texteChronometre("Réflexion", 10_000, 10_000)).toBe("Réflexion · 0 s");
  });
});
