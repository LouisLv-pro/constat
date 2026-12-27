import { describe, expect, it } from "vitest";

// Spec 70, décision 0020 : clé d'ordre fractionnaire en base 62, tri des lignes, déplacement
// d'une épinglée. Logique pure, dans `features/projets/ordre.ts` (module à créer). Chargé par un
// import dynamique : tant qu'il manque, ces tests échouent sans casser la compilation.
//
// Contrats supposés :
// - `cleEntre(avant?, apres?)` : clé strictement entre les deux bornes (absente : pas de borne) ;
//   lève si `avant >= apres`.
// - `trierLignes(lignes, activite)` : nouvelle liste ; épinglées par `ordre` croissant (comparaison
//   de chaînes, pas `localeCompare`), épinglées sans `ordre` ensuite par activité décroissante,
//   puis les autres par activité décroissante.
// - `deplacement(epinglees, id, sens)` : `epinglees` dans l'ordre affiché ; rend la seule écriture
//   à faire (`{ id, ordre }`), ou `null` si la ligne est déjà au bord.

interface LigneTriable {
  id: string;
  epingle?: boolean;
  ordre?: string;
}

interface ModuleOrdre {
  cleEntre: (avant?: string, apres?: string) => string;
  trierLignes: <T extends LigneTriable>(
    lignes: readonly T[],
    activite: (ligne: T) => string,
  ) => T[];
  deplacement: (
    epinglees: readonly LigneTriable[],
    id: string,
    sens: -1 | 1,
  ) => { id: string; ordre: string } | null;
}

const CHEMIN = "./ordre";

async function charger(): Promise<ModuleOrdre> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleOrdre;
}

const FORMAT = /^[0-9A-Za-z]{1,64}$/;

/** Générateur pseudo-aléatoire déterministe (même suite à chaque lancement). */
function aleatoire(graine: number): () => number {
  let etat = graine;
  return () => {
    etat = (etat * 1103515245 + 12345) % 2147483648;
    return etat / 2147483648;
  };
}

function entre(avant: string | undefined, cle: string, apres: string | undefined) {
  expect(cle).toMatch(FORMAT);
  if (avant !== undefined) expect(cle > avant, `${avant} < ${cle}`).toBe(true);
  if (apres !== undefined) expect(cle < apres, `${cle} < ${apres}`).toBe(true);
}

describe("cleEntre (décision 0020)", () => {
  // Bug attrapé : sans bornes, une clé vide ou hors base 62 que Python refuserait.
  it("sans bornes, rend une clé base 62 non vide", async () => {
    const { cleEntre } = await charger();
    entre(undefined, cleEntre(), undefined);
  });

  // Bug attrapé : une seule borne mal gérée (clé égale à la borne, ou du mauvais côté).
  it("avec une seule borne, rend une clé strictement après ou strictement avant", async () => {
    const { cleEntre } = await charger();
    for (const borne of ["V", "a", "z", "zzz", "1", "V0", "Zz9"]) {
      entre(borne, cleEntre(borne), undefined);
      entre(undefined, cleEntre(undefined, borne), borne);
    }
  });

  // Bug attrapé : moyenne arithmétique qui retombe sur une borne entre clés adjacentes
  // (« a » et « b ») ou de longueurs différentes (« a » et « a1 »).
  it("entre deux clés adjacentes ou de longueurs différentes, rend une clé strictement entre", async () => {
    const { cleEntre } = await charger();
    const paires: [string, string][] = [
      ["a", "b"],
      ["9", "A"],
      ["Z", "a"],
      ["a", "a1"],
      ["aV", "b"],
      ["a", "azzzz"],
      ["V", "V01"],
      ["0V", "1"],
    ];
    for (const [avant, apres] of paires) entre(avant, cleEntre(avant, apres), apres);
  });

  // Bug attrapé : comparaison par `localeCompare` (où « a » < « Z ») au lieu de l'ordre des
  // octets (où « Z » < « a ») : le front et Python ne trieraient plus pareil.
  it("respecte l'ordre lexicographique des octets, majuscules avant minuscules", async () => {
    const { cleEntre } = await charger();
    entre("Z", cleEntre("Z", "a"), "a");
    entre("9", cleEntre("9", "A"), "A");
  });

  // Bug attrapé : bornes inversées acceptées, qui rendent une clé hors de l'intervalle voulu.
  it("refuse des bornes inversées ou égales", async () => {
    const { cleEntre } = await charger();
    expect(() => cleEntre("b", "a")).toThrow();
    expect(() => cleEntre("a", "a")).toThrow();
  });

  // Bug attrapé : un caractère ajouté à chaque insertion au même endroit dépasse 64 caractères,
  // que Python refuse ensuite.
  it("100 insertions répétées au même endroit restent sous 64 caractères", async () => {
    const { cleEntre } = await charger();
    let tete = cleEntre();
    let queue = tete;
    let haut = cleEntre(tete);
    for (let i = 0; i < 100; i++) {
      const avantTete = cleEntre(undefined, tete);
      entre(undefined, avantTete, tete);
      tete = avantTete;

      const apresQueue = cleEntre(queue);
      entre(queue, apresQueue, undefined);
      queue = apresQueue;

      const milieu = cleEntre(tete, haut);
      entre(tete, milieu, haut);
      haut = milieu;
    }
  });

  // Bug attrapé : une clé produite contre laquelle on ne peut plus insérer (« A0 » juste après
  // « A », ou « 0 » en tête) : la liste se bloque après quelques déplacements.
  it("toute clé produite reste insérable des deux côtés", async () => {
    const { cleEntre } = await charger();
    const hasard = aleatoire(70);
    const cles = [cleEntre()];
    for (let i = 0; i < 200; i++) {
      const triees = [...cles].sort();
      const position = Math.floor(hasard() * (triees.length + 1));
      const avant = triees[position - 1];
      const apres = triees[position];
      const cle = cleEntre(avant, apres);
      entre(avant, cle, apres);
      cles.push(cle);
    }
    for (const cle of cles) {
      entre(cle, cleEntre(cle), undefined);
      entre(undefined, cleEntre(undefined, cle), cle);
    }
  });
});

describe("trierLignes (décision 0020, point 3)", () => {
  interface Ligne extends LigneTriable {
    activite: string;
  }
  const activite = (l: Ligne) => l.activite;

  // Bug attrapé : épinglées gardées dans l'ordre du serveur, `localeCompare`, épinglée sans
  // ordre placée avant celles qui en ont, ou les autres triées par ancienneté.
  it("épinglées par ordre, épinglées sans ordre par activité, puis les autres par activité", async () => {
    const { trierLignes } = await charger();
    const lignes: Ligne[] = [
      { id: "ancienne", activite: "2026-12-10T09:00:00Z" },
      { id: "epinglee-a", epingle: true, ordre: "a", activite: "2026-11-01T09:00:00Z" },
      { id: "sans-ordre-vieille", epingle: true, activite: "2026-12-01T09:00:00Z" },
      { id: "epinglee-Z", epingle: true, ordre: "Z", activite: "2026-10-01T09:00:00Z" },
      { id: "sans-ordre-recente", epingle: true, activite: "2026-12-05T09:00:00Z" },
      { id: "recente", activite: "2026-12-12T09:00:00Z" },
      // Un `ordre` resté sur une ligne désépinglée ne la remonte pas.
      { id: "desepinglee", epingle: false, ordre: "0", activite: "2026-12-11T09:00:00Z" },
    ];

    expect(trierLignes(lignes, activite).map((l) => l.id)).toEqual([
      "epinglee-Z",
      "epinglee-a",
      "sans-ordre-recente",
      "sans-ordre-vieille",
      "recente",
      "desepinglee",
      "ancienne",
    ]);
  });

  // Bug attrapé : tri en place qui modifie la liste reçue (l'état React de l'appelant).
  it("ne modifie pas la liste reçue", async () => {
    const { trierLignes } = await charger();
    const lignes: Ligne[] = [
      { id: "b", activite: "2026-12-01T09:00:00Z" },
      { id: "a", epingle: true, ordre: "V", activite: "2026-11-01T09:00:00Z" },
    ];
    trierLignes(lignes, activite);
    expect(lignes.map((l) => l.id)).toEqual(["b", "a"]);
  });

  // Bug attrapé : une liste vide qui lève.
  it("rend une liste vide pour une liste vide", async () => {
    const { trierLignes } = await charger();
    expect(trierLignes([], activite)).toEqual([]);
  });
});

describe("deplacement (spec 70 : Monter et Descendre n'écrivent qu'une clé)", () => {
  const epinglees: LigneTriable[] = [
    { id: "a", epingle: true, ordre: "V" },
    { id: "b", epingle: true, ordre: "k" },
    { id: "c", epingle: true, ordre: "w" },
  ];

  // Bug attrapé : les deux lignes échangent leurs clés (deux écritures), ou la nouvelle clé
  // n'est pas entre les nouvelles voisines.
  it("monter place la ligne entre les deux qui la précèdent, en une seule écriture", async () => {
    const { deplacement } = await charger();
    const ecriture = deplacement(epinglees, "c", -1);
    expect(ecriture?.id).toBe("c");
    entre("V", ecriture?.ordre ?? "", "k");
  });

  // Bug attrapé : descendre calculé avec la voisine du dessus au lieu des deux du dessous.
  it("descendre place la ligne entre les deux qui la suivent", async () => {
    const { deplacement } = await charger();
    const ecriture = deplacement(epinglees, "a", 1);
    expect(ecriture?.id).toBe("a");
    entre("k", ecriture?.ordre ?? "", "w");
  });

  // Bug attrapé : monter en deuxième position ou descendre en avant-dernière borne mal la clé.
  it("vers le bord, la clé n'a qu'une borne", async () => {
    const { deplacement } = await charger();
    entre(undefined, deplacement(epinglees, "b", -1)?.ordre ?? "", "V");
    entre("w", deplacement(epinglees, "b", 1)?.ordre ?? "", undefined);
  });

  // Bug attrapé : la première remonte (clé avant elle-même), la dernière descend, sans effet
  // visible mais avec une écriture.
  it("la première ne monte pas, la dernière ne descend pas", async () => {
    const { deplacement } = await charger();
    expect(deplacement(epinglees, "a", -1)).toBeNull();
    expect(deplacement(epinglees, "c", 1)).toBeNull();
    expect(deplacement(epinglees, "inconnue", 1)).toBeNull();
  });
});
