import { describe, expect, it } from "vitest";
import { silenceDuTour } from "./tour";

// Spec 09, « État du tour » : attente, statut différé de 400 ms, région `aria-live`.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `features/chat/tour.ts`, sans
// minuteur : le temps est un argument `maintenant` (millisecondes) ;
// - `DELAI_STATUT_MS` : 400 ;
// - `textesAttente({ enCours, premierMorceauRecu })` : « L'agent réfléchit » entre l'envoi et le
//   premier morceau de réponse, `null` sinon ;
// - `creerStatutDiffere()` : `{ definir(statut | null, maintenant), visible(maintenant),
//   prochainReveil(maintenant) }`. `visible` rend le statut affiché ou `null` ; `prochainReveil`
//   rend le délai (ms) avant le prochain changement d'affichage, ou `null` s'il n'y en a pas ;
// - `annonceDeChangement(avant, apres)` avec `{ enCours, statut, validation, erreur }` rend le
//   texte à annoncer dans la région `aria-live` (une seule fois par changement), ou `null`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface StatutDiffere {
  definir: (statut: string | null, maintenant: number) => void;
  visible: (maintenant: number) => string | null;
  prochainReveil: (maintenant: number) => number | null;
}
interface EtatAnnonce {
  enCours: boolean;
  statut: string | null;
  validation: boolean;
  erreur: boolean;
}
interface ModuleTour {
  DELAI_STATUT_MS: number;
  textesAttente: (etat: { enCours: boolean; premierMorceauRecu: boolean }) => string | null;
  creerStatutDiffere: () => StatutDiffere;
  annonceDeChangement: (avant: EtatAnnonce, apres: EtatAnnonce) => string | null;
}

const CHEMIN = "./tour";

async function charger(): Promise<ModuleTour> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleTour;
}

describe("DELAI_STATUT_MS", () => {
  // Bug attrapé : un autre délai que celui de la spec.
  it("vaut 400", async () => {
    const { DELAI_STATUT_MS } = await charger();

    expect(DELAI_STATUT_MS).toBe(400);
  });
});

describe("textesAttente", () => {
  // Bug attrapé : entre l'envoi et la réponse, le vide (aucun signe que l'agent travaille).
  it("dit « L'agent réfléchit » entre l'envoi et le premier morceau", async () => {
    const { textesAttente } = await charger();

    expect(textesAttente({ enCours: true, premierMorceauRecu: false })).toBe("L'agent réfléchit");
  });

  // Bug attrapé : l'indicateur reste affiché au-dessus de la réponse qui arrive.
  it("disparaît dès le premier morceau", async () => {
    const { textesAttente } = await charger();

    expect(textesAttente({ enCours: true, premierMorceauRecu: true })).toBeNull();
  });

  // Bug attrapé : l'indicateur s'affiche au repos, sur un fil rouvert.
  it("n'apparaît pas hors d'un tour", async () => {
    const { textesAttente } = await charger();

    expect(textesAttente({ enCours: false, premierMorceauRecu: false })).toBeNull();
  });
});

describe("silenceDuTour (spec 106)", () => {
  const entreDeuxEtapes = {
    enCours: true,
    premierMorceauRecu: true,
    outilEnCours: false,
    ecrit: false,
  };

  // Bug attrapé : quatre secondes sans rien à l'écran entre un outil fini et la réponse.
  it("dit « L'agent réfléchit » quand l'outil a fini et que rien ne s'écrit", () => {
    expect(silenceDuTour(entreDeuxEtapes)).toBe("L'agent réfléchit");
  });

  // Bug attrapé : le texte s'affiche à côté de la réponse, d'un outil qui tourne ou au repos.
  it.each([{ ecrit: true }, { outilEnCours: true }, { enCours: false }])(
    "se tait quand autre chose le dit : %o",
    (etat) => {
      expect(silenceDuTour({ ...entreDeuxEtapes, ...etat })).toBeNull();
    },
  );
});

describe("creerStatutDiffere", () => {
  // Bug attrapé : un statut très court (« Requête en cours » 100 ms) clignote à l'écran.
  it("n'affiche pas un statut avant 400 ms", async () => {
    const { creerStatutDiffere } = await charger();
    const statut = creerStatutDiffere();

    statut.definir("Requête en cours", 1000);

    expect(statut.visible(1000)).toBeNull();
    expect(statut.visible(1399)).toBeNull();
  });

  // Bug attrapé : le statut n'apparaît jamais, ou un cran trop tard.
  it("affiche le statut après 400 ms d'attente", async () => {
    const { creerStatutDiffere } = await charger();
    const statut = creerStatutDiffere();

    statut.definir("Requête en cours", 1000);

    expect(statut.visible(1400)).toBe("Requête en cours");
    expect(statut.visible(1900)).toBe("Requête en cours");
  });

  // Bug attrapé : un statut qui finit en moins de 400 ms apparaît quand même, en retard.
  it("n'affiche jamais un statut retiré avant les 400 ms", async () => {
    const { creerStatutDiffere } = await charger();
    const statut = creerStatutDiffere();

    statut.definir("Requête en cours", 1000);
    statut.definir(null, 1200);

    expect(statut.visible(1200)).toBeNull();
    expect(statut.visible(1500)).toBeNull();
    expect(statut.visible(2000)).toBeNull();
  });

  // Bug attrapé : un statut affiché disparaît aussitôt retiré (clignotement).
  it("garde un statut affiché au moins 400 ms", async () => {
    const { creerStatutDiffere } = await charger();
    const statut = creerStatutDiffere();
    statut.definir("Composition du support", 1000);
    expect(statut.visible(1400)).toBe("Composition du support");

    statut.definir(null, 1450);

    expect(statut.visible(1450)).toBe("Composition du support");
    expect(statut.visible(1799)).toBe("Composition du support");
    expect(statut.visible(1800)).toBeNull();
  });

  // Bug attrapé : un statut affiché longtemps reste après son retrait.
  it("retire tout de suite un statut affiché depuis plus de 400 ms", async () => {
    const { creerStatutDiffere } = await charger();
    const statut = creerStatutDiffere();
    statut.definir("Requête en cours", 1000);

    statut.definir(null, 3000);

    expect(statut.visible(3000)).toBeNull();
  });

  // Bug attrapé : le minuteur de l'interface ne sait pas quand se réveiller (délai faux).
  it("annonce le délai avant le prochain changement d'affichage", async () => {
    const { creerStatutDiffere } = await charger();
    const statut = creerStatutDiffere();
    expect(statut.prochainReveil(500)).toBeNull();

    statut.definir("Requête en cours", 1000);
    expect(statut.prochainReveil(1000)).toBe(400);
    expect(statut.prochainReveil(1100)).toBe(300);

    // Affiché à 1400, retiré à 1450 : disparaît à 1800.
    statut.definir(null, 1450);
    expect(statut.prochainReveil(1450)).toBe(350);
    expect(statut.prochainReveil(1800)).toBeNull();
  });
});

describe("annonceDeChangement après « Arrêter »", () => {
  // Bug attrapé : un arrêt demandé par l'utilisateur est annoncé comme une réponse terminée.
  it("annonce l'arrêt, pas une réponse terminée", async () => {
    const { annonceDeChangement } = await import("./tour");
    const enCours = { enCours: true, statut: null, validation: false, erreur: false };

    expect(annonceDeChangement(enCours, { ...enCours, enCours: false, arrete: true })).toBe(
      "Tour arrêté",
    );
    expect(annonceDeChangement(enCours, { ...enCours, enCours: false, arrete: false })).toBe(
      "Réponse terminée",
    );
  });
});

describe("annonceDeChangement", () => {
  const repos: EtatAnnonce = { enCours: false, statut: null, validation: false, erreur: false };

  // Bug attrapé : chaque morceau de réponse relance l'annonce (le lecteur d'écran relit tout).
  it("n'annonce rien tant que l'état ne change pas", async () => {
    const { annonceDeChangement } = await charger();
    const etat = { ...repos, enCours: true };

    expect(annonceDeChangement(etat, { ...etat })).toBeNull();
  });

  // Bug attrapé : le début du tour est annoncé comme un statut (bruit avant tout vrai état).
  it("n'annonce pas le simple début d'un tour", async () => {
    const { annonceDeChangement } = await charger();

    expect(annonceDeChangement(repos, { ...repos, enCours: true })).toBeNull();
  });

  // Bug attrapé : un statut visible n'est pas annoncé.
  it("annonce un statut qui apparaît", async () => {
    const { annonceDeChangement } = await charger();
    const avant = { ...repos, enCours: true };

    expect(annonceDeChangement(avant, { ...avant, statut: "Requête en cours" })).toBe(
      "Requête en cours",
    );
  });

  // Bug attrapé : le retrait d'un statut en cours de tour est annoncé comme un état.
  it("n'annonce pas la disparition d'un statut", async () => {
    const { annonceDeChangement } = await charger();
    const avant = { ...repos, enCours: true, statut: "Requête en cours" };

    expect(annonceDeChangement(avant, { ...avant, statut: null })).toBeNull();
  });

  // Bug attrapé : une validation en attente passe inaperçue pour qui n'a pas la vue.
  it("annonce « Validation requise » quand une validation arrive", async () => {
    const { annonceDeChangement } = await charger();
    const avant = { ...repos, enCours: true };

    expect(annonceDeChangement(avant, { ...avant, validation: true })).toBe("Validation requise");
  });

  // Bug attrapé : le tour interrompu pour validation (il s'arrête) est annoncé « terminé ».
  it("annonce la validation, pas la fin, quand le tour s'arrête pour la demander", async () => {
    const { annonceDeChangement } = await charger();
    const avant = { ...repos, enCours: true };

    expect(annonceDeChangement(avant, { ...repos, validation: true })).toBe("Validation requise");
  });

  // Bug attrapé : la fin de la réponse n'est pas annoncée.
  it("annonce « Réponse terminée » à la fin d'un tour sans erreur", async () => {
    const { annonceDeChangement } = await charger();

    expect(annonceDeChangement({ ...repos, enCours: true }, repos)).toBe("Réponse terminée");
  });

  // Bug attrapé : un tour en erreur est annoncé « terminé » comme un succès.
  it("annonce « Erreur » quand le tour échoue", async () => {
    const { annonceDeChangement } = await charger();

    expect(annonceDeChangement({ ...repos, enCours: true }, { ...repos, erreur: true })).toBe(
      "Erreur",
    );
  });

  // Bug attrapé : un fil rouvert au repos annonce « Réponse terminée » à l'ouverture.
  it("n'annonce rien d'un repos à un repos", async () => {
    const { annonceDeChangement } = await charger();

    expect(annonceDeChangement(repos, { ...repos })).toBeNull();
  });
});
