import { describe, expect, it } from "vitest";
import { boutonReflexion, champRaisonnement, libelleNiveauTour, menuReflexion } from "./reflexion";

// Spec 61, corrections de relecture : niveau non résolu, défaut du harnais, niveau d'agent
// inexistant, libellé du détail du tour.

const CINQ = ["low", "medium", "high", "xhigh", "max"];

describe("clé raisonnement de l'envoi", () => {
  // Bug attrapé : tant que le catalogue n'est pas chargé, l'envoi pose `raisonnement: null` et
  // remet en Auto un fil gardé en `high`.
  it("n'ajoute aucune clé tant que le niveau n'est pas résolu", () => {
    expect(champRaisonnement(null, false)).toEqual({});
    expect("raisonnement" in champRaisonnement(null, false)).toBe(false);
    expect(champRaisonnement("high", false)).toEqual({});
  });

  // Bug attrapé : une fois résolu, Auto n'envoie plus la clé et le point de reprise garde l'ancien.
  it("pose la clé, null pour Auto, une fois le niveau résolu", () => {
    expect(champRaisonnement(null, true)).toEqual({ raisonnement: null });
    expect(champRaisonnement("max", true)).toEqual({ raisonnement: "max" });
  });
});

describe("ligne Auto et défaut du harnais", () => {
  // Bug attrapé : « défaut du fournisseur » affiché alors que le harnais impose son niveau.
  it("annonce le défaut du harnais quand il est posé et déclaré par le modèle", () => {
    const auto = menuReflexion(CINQ, "medium", null, "high")?.[0];

    expect(auto?.libelle).toBe("Auto (Poussée)");
    expect(auto?.mention).toBe("défaut du harnais");
  });

  // Bug attrapé : un défaut du harnais que le modèle ne déclare pas (ignoré par le serveur) est
  // annoncé quand même.
  it("garde le défaut du fournisseur quand le modèle ne déclare pas celui du harnais", () => {
    const auto = menuReflexion(["low", "medium"], "medium", null, "max")?.[0];
    const vide = menuReflexion(CINQ, null, null, "")?.[0];

    expect(auto?.libelle).toBe("Auto (Moyenne)");
    expect(auto?.mention).toBe("défaut du fournisseur");
    expect(vide?.libelle).toBe("Auto");
    expect(vide?.mention).toBe("défaut du fournisseur");
  });
});

describe("verrou de l'agent", () => {
  // Bug attrapé : le bouton affiche le niveau d'un agent que le modèle retenu ne déclare pas,
  // alors que le serveur l'ignore.
  it("affiche Auto, verrouillé, quand le modèle ne déclare pas le niveau de l'agent", () => {
    const bouton = boutonReflexion({ courant: "low", agent: "max", niveaux: ["low", "medium"] });

    expect(bouton.libelle).toBe("Auto");
    expect(bouton.nomAccessible).toBe("Réflexion : Auto");
    expect(bouton.verrouille).toBe(true);
    expect(bouton.raison).toMatch(/n'existe pas pour ce modèle/);
  });

  // Bug attrapé : la vérification des niveaux casse le cas ordinaire.
  it("garde le niveau de l'agent quand le modèle le déclare", () => {
    const bouton = boutonReflexion({ courant: null, agent: "high", niveaux: CINQ });

    expect(bouton.libelle).toBe("Poussée");
    expect(bouton.verrouille).toBe(true);
  });
});

describe("détail du tour", () => {
  // Bug attrapé : la valeur brute `high` s'affiche, ou une valeur inconnue devient « Auto ».
  it("traduit un niveau connu et laisse une valeur inconnue telle quelle", () => {
    expect(libelleNiveauTour("high")).toBe("Poussée");
    expect(libelleNiveauTour("minimal")).toBe("minimal");
  });
});
