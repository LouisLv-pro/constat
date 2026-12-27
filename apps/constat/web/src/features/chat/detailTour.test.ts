import { describe, expect, it } from "vitest";

// Spec 41, interface : le volet « Détail du tour » sous la dernière réponse. Il marque les sections
// réduites ou coupées, met en évidence la part de l'entrée lue en cache, et n'existe que pour le
// dernier tour du fil.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/detailTour.ts` :
// - `marqueSection(section)` : le texte du marquage d'une section de la tête, `null` si rien à
//   marquer. `section` : `{ etat: "complete" | "reduite" | "coupee" | "vide", niveau?, manquants? }`
//   (le relevé de l'agent, `detail_du_tour.tete.sections.<nom>`). Réduite : contient « réduite » et
//   le niveau en clair (`sans_exemples` : « sans exemples ») ; coupée : contient « coupée » et le
//   compte de ce qui manque ; vide : contient « vide » ; complète : `null` ;
// - `texteCache(appels)` : « 71 % de l'entrée lue en cache », la part des tokens d'entrée (hors
//   cache + lus + écrits, de tous les appels du tour) qui a été lue en cache, arrondie à l'entier ;
//   `null` sans appel ni entrée. `appels` : `{ entree, cache_lu, cache_ecrit, sortie }[]` ;
// - `indiceLienDetail(types, detailPresent)` : l'indice, dans la liste des messages d'un fil
//   (`"human"` ou `"ai"`), du message sous lequel s'affiche le lien « Détail du tour » : le dernier
//   message `"ai"`, et seulement si le fil porte un détail ; sinon `null`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Section {
  etat: "complete" | "reduite" | "coupee" | "vide";
  niveau?: string | null;
  manquants?: number | null;
}
interface AppelModele {
  entree: number;
  cache_lu: number;
  cache_ecrit: number;
  sortie: number;
}
interface ModuleDetail {
  marqueSection: (section: Section) => string | null;
  texteCache: (appels: AppelModele[]) => string | null;
  indiceLienDetail: (types: string[], detailPresent: boolean) => number | null;
}

const CHEMIN = "./detailTour";

async function charger(): Promise<ModuleDetail> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleDetail>;
  return module as ModuleDetail;
}

// Les espaces insécables des formats français ne gênent pas la comparaison.
const plat = (texte: string | null) => (texte ?? "").replace(/\s/g, " ");

describe("marqueSection", () => {
  // Bug attrapé : une section réduite affichée comme les autres : l'utilisateur ne voit pas que
  // les sources ont perdu leurs exemples.
  it("marque une section réduite avec son niveau en clair", async () => {
    const { marqueSection } = await charger();
    const texte = plat(marqueSection({ etat: "reduite", niveau: "sans_exemples" }));
    expect(texte).toContain("réduite");
    expect(texte).toContain("sans exemples");
  });

  // Bug attrapé : section coupée sans le compte de ce qui manque.
  it("marque une section coupée avec ce qui manque", async () => {
    const { marqueSection } = await charger();
    const texte = plat(marqueSection({ etat: "coupee", manquants: 1234 }));
    expect(texte).toContain("coupée");
    expect(texte.replace(/ /g, "")).toContain("1234");
  });

  // Bug attrapé : une section vide passe sous silence (le glossaire « absent du contexte »
  // n'est plus repérable, c'est l'exemple de la spec).
  it("marque une section vide", async () => {
    const { marqueSection } = await charger();
    expect(plat(marqueSection({ etat: "vide" }))).toContain("vide");
  });

  // Bug attrapé : du bruit sur chaque section complète (tout est marqué, plus rien ne ressort).
  it("ne marque pas une section complète", async () => {
    const { marqueSection } = await charger();
    expect(marqueSection({ etat: "complete" })).toBeNull();
  });
});

describe("texteCache", () => {
  // Bug attrapé : part calculée sur le dernier appel seulement, ou sur la sortie, ou en prenant
  // les tokens lus en cache pour une part de l'entrée hors cache.
  it("rend la part de l'entrée lue en cache sur l'ensemble des appels du tour", async () => {
    const { texteCache } = await charger();
    const appels = [
      { entree: 100, cache_lu: 300, cache_ecrit: 0, sortie: 50 },
      { entree: 190, cache_lu: 410, cache_ecrit: 0, sortie: 700 },
    ];
    expect(plat(texteCache(appels))).toContain("71 % de l'entrée lue en cache");
  });

  // Bug attrapé : l'écriture de cache oubliée au dénominateur (la part monte à 100 %).
  it("compte l'écriture de cache dans l'entrée", async () => {
    const { texteCache } = await charger();
    const appels = [{ entree: 100, cache_lu: 100, cache_ecrit: 200, sortie: 10 }];
    expect(plat(texteCache(appels))).toContain("25 % de l'entrée lue en cache");
  });

  // Bug attrapé : division par zéro affichée (« NaN % ») quand le tour n'a fait aucun appel
  // (tour arrêté par une garde).
  it("ne rend rien sans appel au modèle", async () => {
    const { texteCache } = await charger();
    expect(texteCache([])).toBeNull();
  });
});

describe("indiceLienDetail", () => {
  // Bug attrapé : lien sous chaque réponse (les tours anciens n'ont plus de détail), ou sous le
  // message de l'utilisateur.
  it("place le lien sous la dernière réponse seulement", async () => {
    const { indiceLienDetail } = await charger();
    expect(indiceLienDetail(["human", "ai", "human", "ai"], true)).toBe(3);
  });

  // Bug attrapé : un tour en cours (dernier message de l'utilisateur) relié à la réponse d'avant.
  it("place le lien sous la dernière réponse même quand l'utilisateur vient de parler", async () => {
    const { indiceLienDetail } = await charger();
    expect(indiceLienDetail(["human", "ai", "human"], true)).toBe(1);
  });

  // Bug attrapé : lien vers un détail qui n'existe pas (fil d'avant la spec).
  it("ne place aucun lien sans détail", async () => {
    const { indiceLienDetail } = await charger();
    expect(indiceLienDetail(["human", "ai"], false)).toBeNull();
  });

  // Bug attrapé : indice -1 ou erreur sur un fil sans réponse.
  it("ne place aucun lien sans réponse", async () => {
    const { indiceLienDetail } = await charger();
    expect(indiceLienDetail(["human"], true)).toBeNull();
    expect(indiceLienDetail([], true)).toBeNull();
  });
});
