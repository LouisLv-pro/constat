import { describe, expect, it } from "vitest";
import * as etatInterface from "@/lib/etatInterface";

// Spec 49, « Mise en page selon la largeur » :
// - 1360 px et plus : barre ouverte (288 px), panneau du support à côté et redimensionnable ;
// - 1000 à 1359 px : barre repliée en bande d'icônes (56 px), panneau à côté avec 480 px au moins
//   pour la conversation ;
// - moins de 1000 px : barre repliée s'ouvrant par-dessus, panneau par-dessus en pleine largeur ;
// - la barre se replie/déplie à la main (`⌘\`), choix tenu jusqu'au changement de palier ;
// - la largeur du panneau est gardée sur le poste (`etatInterface.largeurSupport`) et bornée à
//   chaque changement de taille de la fenêtre, pas seulement à l'ouverture ;
// - la conversation garde toujours 360 px au moins, en dessous le panneau passe par-dessus ;
// - le séparateur du panneau porte `aria-valuemin`, `aria-valuemax` et `aria-valuenow` ;
// - le sélecteur d'agent et de modèle passe sous la saisie quand la conversation fait < 480 px.
//
// Forme fixée par ces tests (module pur `lib/miseEnPage.ts`) :
// - constantes : `SEUIL_LARGE` (1360), `SEUIL_MOYEN` (1000), `LARGEUR_BARRE_OUVERTE` (288),
//   `LARGEUR_BARRE_ICONES` (56), `LARGEUR_CONVERSATION_MIN` (360),
//   `LARGEUR_CONVERSATION_MOYEN_MIN` (480), `LARGEUR_PANNEAU_MIN` (360),
//   `LARGEUR_PANNEAU_DEFAUT` (720), `SEUIL_SELECTEUR_SAISIE` (480) ;
// - `palierFenetre(largeurFenetre)` -> `"large" | "moyen" | "etroit"` ;
// - `basculerBarreManuellement(etatCourant, largeurFenetre)` -> `ChoixBarre` (`{ palier, ouverte }`) ;
// - `choixBarreApresRedimensionnement(choix, largeurFenetre)` -> `ChoixBarre | null` (oublié au
//   changement de palier) ;
// - `calculerMiseEnPage({ largeurFenetre, supportOuvert, largeurSupportGardee, choixBarre })` ->
//   `MiseEnPage` : `{ palier, barre, panneau, largeurConversation, selecteurSousSaisie }` ;
// - `largeurSupportInitiale(stockage)` et `enregistrerLargeurSupport(stockage, largeur)` (sur
//   `etatInterface`).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type PalierFenetre = "large" | "moyen" | "etroit";

interface ChoixBarre {
  palier: PalierFenetre;
  ouverte: boolean;
}

interface EtatBarre {
  /** `fixe` (288 px), `icones` (56 px) ou `superposee` (par-dessus la conversation, 0 px en flux). */
  mode: "fixe" | "icones" | "superposee";
  ouverte: boolean;
  /** Largeur visuelle de la barre quand elle est affichée (288, 56 ou 0 si repliée hors flux). */
  largeur: number;
  /** Largeur consommée dans le flux horizontal à côté de la conversation (288, 56 ou 0). */
  largeurFlux: number;
}

interface SeparateurPanneau {
  valuemin: number;
  valuemax: number;
  valuenow: number;
}

interface EtatPanneau {
  mode: "ferme" | "cote" | "superpose";
  redimensionnable: boolean;
  largeur: number;
  separateur: SeparateurPanneau | null;
}

interface MiseEnPage {
  palier: PalierFenetre;
  barre: EtatBarre;
  panneau: EtatPanneau;
  largeurConversation: number;
  selecteurSousSaisie: boolean;
}

interface EntreeMiseEnPage {
  largeurFenetre: number;
  supportOuvert: boolean;
  largeurSupportGardee?: number | null;
  choixBarre?: ChoixBarre | null;
}

interface ModuleMiseEnPage {
  SEUIL_LARGE: number;
  SEUIL_MOYEN: number;
  LARGEUR_BARRE_OUVERTE: number;
  LARGEUR_BARRE_ICONES: number;
  LARGEUR_CONVERSATION_MIN: number;
  LARGEUR_CONVERSATION_MOYEN_MIN: number;
  LARGEUR_PANNEAU_MIN: number;
  LARGEUR_PANNEAU_DEFAUT: number;
  SEUIL_SELECTEUR_SAISIE: number;
  palierFenetre: (largeurFenetre: number) => PalierFenetre;
  basculerBarreManuellement: (barreOuverteActuelle: boolean, largeurFenetre: number) => ChoixBarre;
  choixBarreApresRedimensionnement: (
    choix: ChoixBarre | null,
    largeurFenetre: number,
  ) => ChoixBarre | null;
  calculerMiseEnPage: (entree: EntreeMiseEnPage) => MiseEnPage;
  largeurSupportInitiale: (stockage: etatInterface.Stockage) => number;
  enregistrerLargeurSupport: (stockage: etatInterface.Stockage, largeur: number) => void;
}

const CHEMIN = "./miseEnPage";

async function charger(): Promise<ModuleMiseEnPage> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleMiseEnPage;
}

function fauxStockage(
  initial: Record<string, string> = {},
): etatInterface.Stockage & { contenu: Map<string, string> } {
  const contenu = new Map(Object.entries(initial));
  return {
    contenu,
    get length() {
      return contenu.size;
    },
    key: (index) => [...contenu.keys()][index] ?? null,
    getItem: (cle) => contenu.get(cle) ?? null,
    setItem: (cle, valeur) => void contenu.set(cle, valeur),
    removeItem: (cle) => void contenu.delete(cle),
  };
}

describe("paliers et mise en page selon la largeur de la fenêtre", () => {
  // Bug attrapé : bornes de paliers inversées ou strictes (`>` au lieu de `>=`), ce qui fait
  // basculer la barre ou le panneau 1 pixel trop tôt ou trop tard.
  it("classe exactement les bornes 1360/1359 et 1000/999", async () => {
    const { palierFenetre } = await charger();

    expect(palierFenetre(1400)).toBe("large");
    expect(palierFenetre(1360)).toBe("large");
    expect(palierFenetre(1359)).toBe("moyen");
    expect(palierFenetre(1200)).toBe("moyen");
    expect(palierFenetre(1000)).toBe("moyen");
    expect(palierFenetre(999)).toBe("etroit");
    expect(palierFenetre(900)).toBe("etroit");
  });

  // Bug attrapé : à 1400 px, la barre reste repliée ou le panneau n'est pas à côté et
  // redimensionnable, ou le séparateur omet `aria-valuemax`.
  it("à 1400 px : barre ouverte (288 px), panneau à côté redimensionnable, conversation >= 360 px", async () => {
    const { calculerMiseEnPage } = await charger();

    const etat = calculerMiseEnPage({
      largeurFenetre: 1400,
      supportOuvert: true,
      largeurSupportGardee: 720,
    });

    expect(etat.palier).toBe("large");
    expect(etat.barre).toEqual({
      mode: "fixe",
      ouverte: true,
      largeur: 288,
      largeurFlux: 288,
    });
    expect(etat.panneau.mode).toBe("cote");
    expect(etat.panneau.redimensionnable).toBe(true);
    expect(etat.panneau.largeur).toBe(720);
    expect(etat.largeurConversation).toBe(1400 - 288 - 720);
    expect(etat.largeurConversation).toBeGreaterThanOrEqual(360);
    expect(etat.panneau.separateur).toEqual({
      valuemin: 360,
      valuemax: 1400 - 288 - 360,
      valuenow: 720,
    });
  });

  // Bug attrapé : à 1200 px, la barre reste à 288 px (ne laissant presque rien à la conversation)
  // ou le panneau ne laisse pas au moins 480 px à la conversation.
  it("à 1200 px : barre en bande d'icônes (56 px), panneau à côté avec au moins 480 px pour la conversation", async () => {
    const { calculerMiseEnPage } = await charger();

    const etat = calculerMiseEnPage({
      largeurFenetre: 1200,
      supportOuvert: true,
      largeurSupportGardee: 720,
    });

    expect(etat.palier).toBe("moyen");
    expect(etat.barre).toEqual({
      mode: "icones",
      ouverte: false,
      largeur: 56,
      largeurFlux: 56,
    });
    expect(etat.panneau.mode).toBe("cote");
    expect(etat.panneau.redimensionnable).toBe(true);
    expect(etat.largeurConversation).toBeGreaterThanOrEqual(480);
    expect(etat.largeurConversation).toBeGreaterThanOrEqual(360);
    expect(etat.panneau.largeur).toBe(1200 - 56 - 480);
    expect(etat.panneau.separateur).toEqual({
      valuemin: 360,
      valuemax: 1200 - 56 - 480,
      valuenow: 1200 - 56 - 480,
    });
  });

  // Bug attrapé : à 900 px, le panneau reste coincé à côté de la conversation au lieu de passer
  // par-dessus en pleine largeur, ou la barre consomme encore de la place horizontale.
  it("à 900 px : barre repliée par-dessus, panneau par-dessus pleine largeur, conversation >= 360 px", async () => {
    const { calculerMiseEnPage } = await charger();

    const etat = calculerMiseEnPage({
      largeurFenetre: 900,
      supportOuvert: true,
      largeurSupportGardee: 720,
    });

    expect(etat.palier).toBe("etroit");
    expect(etat.barre).toEqual({
      mode: "superposee",
      ouverte: false,
      largeur: 0,
      largeurFlux: 0,
    });
    expect(etat.panneau).toEqual({
      mode: "superpose",
      redimensionnable: false,
      largeur: 900,
      separateur: null,
    });
    expect(etat.largeurConversation).toBe(900);
    expect(etat.largeurConversation).toBeGreaterThanOrEqual(360);
  });

  // Bug attrapé : sans support ouvert, le panneau consomme encore de la largeur ou expose un
  // séparateur inutile.
  it("sans support ouvert, la conversation occupe tout l'espace hors barre", async () => {
    const { calculerMiseEnPage } = await charger();

    const etat = calculerMiseEnPage({
      largeurFenetre: 1400,
      supportOuvert: false,
      largeurSupportGardee: 720,
    });

    expect(etat.panneau).toEqual({
      mode: "ferme",
      redimensionnable: false,
      largeur: 0,
      separateur: null,
    });
    expect(etat.largeurConversation).toBe(1400 - 288);
  });

  // Bug attrapé : quand la barre est dépliée à la main en fenêtre moyenne étroite (1000 px),
  // laisser le panneau à côté ferait passer la conversation sous 360 px (ou le panneau sous 360) :
  // le panneau doit passer par-dessus.
  it("passe le panneau par-dessus si la conversation tomberait sous le plancher minimal", async () => {
    const { calculerMiseEnPage } = await charger();

    const etat = calculerMiseEnPage({
      largeurFenetre: 1000,
      supportOuvert: true,
      largeurSupportGardee: 600,
      choixBarre: { palier: "moyen", ouverte: true },
    });

    // 1000 - 288 = 712 px restants : impossible de tenir panneau (>= 360) et conversation (>= 480).
    expect(etat.panneau.mode).toBe("superpose");
    expect(etat.panneau.redimensionnable).toBe(false);
    expect(etat.panneau.separateur).toBeNull();
    expect(etat.largeurConversation).toBeGreaterThanOrEqual(360);
  });

  // Bug attrapé : le sélecteur d'agent et de modèle reste à côté de la saisie quand la conversation
  // rétrécit sous 480 px et déborde de la colonne.
  it("place le sélecteur d'agent et de modèle sous la saisie seulement sous 480 px de conversation", async () => {
    const { calculerMiseEnPage } = await charger();

    // 1400 - 288 - 720 = 392 px < 480 -> sous la saisie.
    const etroite = calculerMiseEnPage({
      largeurFenetre: 1400,
      supportOuvert: true,
      largeurSupportGardee: 720,
    });
    // 1200 - 56 - 664 = 480 px === 480 -> reste sur la ligne (borne exacte).
    const borne = calculerMiseEnPage({
      largeurFenetre: 1200,
      supportOuvert: true,
      largeurSupportGardee: 664,
    });
    // 1400 - 288 = 1112 px >= 480 -> sur la ligne.
    const large = calculerMiseEnPage({
      largeurFenetre: 1400,
      supportOuvert: false,
    });

    expect(etroite.selecteurSousSaisie).toBe(true);
    expect(borne.selecteurSousSaisie).toBe(false);
    expect(large.selecteurSousSaisie).toBe(false);
  });
});

describe("choix manuel de la barre du projet (⌘\\) et changement de palier", () => {
  // Bug attrapé : le redimensionnement dans le même palier annule le repli manuel de la barre,
  // ou le choix manuel survit au changement de palier et bloque la règle automatique.
  it("replier la barre à la main en fenêtre large tient dans le palier et cède au changement de palier", async () => {
    const { basculerBarreManuellement, choixBarreApresRedimensionnement, calculerMiseEnPage } =
      await charger();

    // À 1400 px (large), la barre est ouverte ; l'utilisateur la replie à la main.
    const choix = basculerBarreManuellement(true, 1400);
    expect(choix).toEqual({ palier: "large", ouverte: false });

    // Encore en palier large (1500 px puis 1360 px) : la barre reste repliée en icônes.
    const apres1500 = choixBarreApresRedimensionnement(choix, 1500);
    expect(apres1500).toEqual(choix);
    const etat1500 = calculerMiseEnPage({
      largeurFenetre: 1500,
      supportOuvert: false,
      choixBarre: apres1500,
    });
    expect(etat1500.barre).toEqual({
      mode: "icones",
      ouverte: false,
      largeur: 56,
      largeurFlux: 56,
    });

    // Passage au palier moyen (1200 px) : le choix manuel est oublié.
    const apres1200 = choixBarreApresRedimensionnement(apres1500, 1200);
    expect(apres1200).toBeNull();

    // Retour au palier large (1400 px) : la barre se rouvre selon la règle du palier.
    const etatRetour = calculerMiseEnPage({
      largeurFenetre: 1400,
      supportOuvert: false,
      choixBarre: apres1200,
    });
    expect(etatRetour.barre.ouverte).toBe(true);
    expect(etatRetour.barre.largeur).toBe(288);
  });

  // Bug attrapé : impossible de déplier la barre à la main en fenêtre moyenne ou étroite, ou la
  // barre dépliée en fenêtre étroite pousse la conversation au lieu de s'ouvrir par-dessus.
  it("déplier la barre à la main en fenêtre étroite l'ouvre par-dessus sans réduire la conversation", async () => {
    const { basculerBarreManuellement, choixBarreApresRedimensionnement, calculerMiseEnPage } =
      await charger();

    const choix = basculerBarreManuellement(false, 900);
    expect(choix).toEqual({ palier: "etroit", ouverte: true });

    // Encore dans le palier étroit (820 px) : reste ouverte par-dessus.
    const encore = choixBarreApresRedimensionnement(choix, 820);
    const etat820 = calculerMiseEnPage({
      largeurFenetre: 820,
      supportOuvert: false,
      choixBarre: encore,
    });
    expect(etat820.barre).toEqual({
      mode: "superposee",
      ouverte: true,
      largeur: 288,
      largeurFlux: 0,
    });
    expect(etat820.largeurConversation).toBe(820);

    // Changement de palier (1100 px) : choix oublié, la barre repasse en bande d'icônes.
    const apres1100 = choixBarreApresRedimensionnement(encore, 1100);
    expect(apres1100).toBeNull();
    const etat1100 = calculerMiseEnPage({
      largeurFenetre: 1100,
      supportOuvert: false,
      choixBarre: apres1100,
    });
    expect(etat1100.barre.mode).toBe("icones");
    expect(etat1100.barre.ouverte).toBe(false);
  });
});

describe("largeur gardée du panneau et bornage au redimensionnement", () => {
  // Bug attrapé : la largeur gardée n'est bornée qu'à l'ouverture (ancien `App.tsx`) ; quand
  // l'utilisateur rétrécit la fenêtre, le panneau déborde et écrase la conversation sous 360 px.
  it("rétrécir la fenêtre borne la largeur gardée du panneau à chaque taille", async () => {
    const { calculerMiseEnPage } = await charger();
    const largeurGardee = 700;

    const a1600 = calculerMiseEnPage({
      largeurFenetre: 1600,
      supportOuvert: true,
      largeurSupportGardee: largeurGardee,
    });
    const a1200 = calculerMiseEnPage({
      largeurFenetre: 1200,
      supportOuvert: true,
      largeurSupportGardee: largeurGardee,
    });
    const a1050 = calculerMiseEnPage({
      largeurFenetre: 1050,
      supportOuvert: true,
      largeurSupportGardee: largeurGardee,
    });

    expect(a1600.panneau.largeur).toBe(700);
    expect(a1200.panneau.largeur).toBe(1200 - 56 - 480);
    expect(a1200.largeurConversation).toBe(480);
    expect(a1050.panneau.largeur).toBe(1050 - 56 - 480);
    expect(a1050.largeurConversation).toBe(480);
  });

  // Bug attrapé : une largeur gardée trop petite (ex. 120 px) ou invalide (NaN, négative)
  // produit un panneau illisible au lieu de respecter la borne minimale de 360 px ou le défaut.
  it("borne aussi vers le bas (360 px) et ignore une largeur gardée invalide", async () => {
    const { calculerMiseEnPage, LARGEUR_PANNEAU_DEFAUT, LARGEUR_PANNEAU_MIN } = await charger();

    const tropPetite = calculerMiseEnPage({
      largeurFenetre: 1600,
      supportOuvert: true,
      largeurSupportGardee: 120,
    });
    const absente = calculerMiseEnPage({
      largeurFenetre: 1600,
      supportOuvert: true,
      largeurSupportGardee: null,
    });

    expect(tropPetite.panneau.largeur).toBe(LARGEUR_PANNEAU_MIN);
    expect(absente.panneau.largeur).toBe(LARGEUR_PANNEAU_DEFAUT);
  });

  // Bug attrapé : la largeur du panneau n'est pas écrite dans `etatInterface` (`constat:interface:v1`)
  // ou n'est pas relue à la réouverture.
  it("garde la largeur du panneau dans etatInterface et la restitue à la réouverture", async () => {
    const { enregistrerLargeurSupport, largeurSupportInitiale, calculerMiseEnPage } =
      await charger();
    const stockage = fauxStockage();

    enregistrerLargeurSupport(stockage, 640);

    // Réouverture : la largeur revient depuis le stockage.
    const relue = largeurSupportInitiale(stockage);
    expect(relue).toBe(640);
    expect(etatInterface.lireEtat(stockage).largeurSupport).toBe(640);

    // En fenêtre large elle revient à 640 ; en fenêtre moyenne rétrécie (1050 px) elle est bornée.
    expect(
      calculerMiseEnPage({
        largeurFenetre: 1600,
        supportOuvert: true,
        largeurSupportGardee: relue,
      }).panneau.largeur,
    ).toBe(640);
    expect(
      calculerMiseEnPage({
        largeurFenetre: 1050,
        supportOuvert: true,
        largeurSupportGardee: relue,
      }).panneau.largeur,
    ).toBe(1050 - 56 - 480);
  });
});
