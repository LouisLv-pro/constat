import { describe, expect, it, vi } from "vitest";

// Spec 33, interface : changer de modèle en cours de fil vide le cache de prompt. L'interface le
// dit avant de valider, puis affiche dans le fil la ligne « Modèle changé : A → B ».
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/changementModele.ts` :
// - `ligneChangement(nomActuel, nomCible)` : « Modèle changé : A → B » ;
// - `creerChangementModele(appliquer)` : `{ demander(actuel, cible, messages), annuler(),
//   confirmer(), enAttente() }`. `actuel` et `cible` sont `{ id, nom }`, `messages` le nombre de
//   messages du fil. Fil vide : `appliquer(cible.id, null)` tout de suite, sans confirmation.
//   Fil commencé : rien n'est appliqué, `enAttente()` rend `{ titre, texte, ligne }` (le texte dit
//   que le cache est perdu, `ligne` est la ligne du fil) ; `confirmer()` appelle
//   `appliquer(cible.id, ligne)` une seule fois et ferme ; `annuler()` ferme sans rien appliquer.
//   Même modèle : rien ne se passe. `enAttente()` rend `null` quand aucune confirmation n'est
//   demandée.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Ref {
  id: string;
  nom: string;
}

interface Attente {
  titre: string;
  texte: string;
  ligne: string;
}

interface Changement {
  demander: (actuel: Ref, cible: Ref, messages: number) => void;
  annuler: () => void;
  confirmer: () => void;
  enAttente: () => Attente | null;
}

interface ModuleChangement {
  ligneChangement: (nomActuel: string, nomCible: string) => string;
  creerChangementModele: (appliquer: (id: string, ligne: string | null) => void) => Changement;
}

const CHEMIN = "./changementModele";

async function charger(): Promise<ModuleChangement> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleChangement>;
  return module as ModuleChangement;
}

const A: Ref = { id: "openrouter:essai/a", nom: "Modèle A" };
const B: Ref = { id: "openrouter:essai/b", nom: "Modèle B" };

describe("ligneChangement", () => {
  // Bug attrapé : la ligne du fil n'a pas le format de la spec (flèche, ordre, ponctuation).
  it("écrit « Modèle changé : A → B »", async () => {
    const { ligneChangement } = await charger();

    expect(ligneChangement("Modèle A", "Modèle B")).toBe("Modèle changé : Modèle A → Modèle B");
  });
});

describe("creerChangementModele", () => {
  // Bug attrapé : le changement s'applique avant l'accord : le cache de prompt du fil est perdu
  // sans que l'utilisateur ait pu renoncer.
  it("demande confirmation dans un fil commencé, sans rien appliquer avant l'accord", async () => {
    const { creerChangementModele } = await charger();
    const appliquer = vi.fn();
    const changement = creerChangementModele(appliquer);

    changement.demander(A, B, 4);

    expect(appliquer).not.toHaveBeenCalled();
    const attente = changement.enAttente();
    expect(attente?.texte).toMatch(/cache/i);
    expect(attente?.titre).toContain("Modèle B");
    expect(attente?.ligne).toBe("Modèle changé : Modèle A → Modèle B");
  });

  // Bug attrapé : la confirmation applique deux fois, ou sans la ligne « Modèle changé » dans le
  // fil.
  it("confirmer applique une seule fois avec la ligne du fil, puis ferme", async () => {
    const { creerChangementModele } = await charger();
    const appliquer = vi.fn();
    const changement = creerChangementModele(appliquer);
    changement.demander(A, B, 4);

    changement.confirmer();
    changement.confirmer();

    expect(appliquer).toHaveBeenCalledTimes(1);
    expect(appliquer).toHaveBeenCalledWith(B.id, "Modèle changé : Modèle A → Modèle B");
    expect(changement.enAttente()).toBeNull();
  });

  // Bug attrapé : annuler applique quand même le changement, ou laisse la boîte ouverte.
  it("annuler ne change rien et ferme", async () => {
    const { creerChangementModele } = await charger();
    const appliquer = vi.fn();
    const changement = creerChangementModele(appliquer);
    changement.demander(A, B, 4);

    changement.annuler();
    changement.confirmer();

    expect(appliquer).not.toHaveBeenCalled();
    expect(changement.enAttente()).toBeNull();
  });

  // Bug attrapé : un fil sans message (rien en cache à perdre) demande quand même confirmation et
  // ajoute une ligne « Modèle changé » avant le premier message.
  it("dans un fil vide, applique tout de suite, sans confirmation ni ligne", async () => {
    const { creerChangementModele } = await charger();
    const appliquer = vi.fn();
    const changement = creerChangementModele(appliquer);

    changement.demander(A, B, 0);

    expect(appliquer).toHaveBeenCalledOnce();
    expect(appliquer).toHaveBeenCalledWith(B.id, null);
    expect(changement.enAttente()).toBeNull();
  });

  // Bug attrapé : choisir le modèle déjà retenu vide le cache pour rien (confirmation et ligne
  // « A → A »).
  it("ne fait rien quand la cible est le modèle actuel", async () => {
    const { creerChangementModele } = await charger();
    const appliquer = vi.fn();
    const changement = creerChangementModele(appliquer);

    changement.demander(A, { ...A }, 4);

    expect(appliquer).not.toHaveBeenCalled();
    expect(changement.enAttente()).toBeNull();
  });
});
