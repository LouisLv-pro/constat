import { describe, expect, it, vi } from "vitest";
import * as rubriques from "@/features/parametres/rubriques";

// Spec 43, « Registre de commandes » et « Interface » (rubrique Raccourcis) : un seul registre
// dans l'interface alimente la palette, les raccourcis clavier et la rubrique « Raccourcis ».
//
// Forme fixée par ces tests (module pur `features/palette/registre.ts`) :
// - `Commande` : `{ id, libelle, groupe, motsCles, raccourci, disponible, lancer }` ;
// - `EtatCommandes` : `{ projetOuvert, supportAffiche, tourEnCours, fileNonVide, aDernierMessage,
//   versionSupport, nombreVersionsSupport, paletteOuverte }` ;
// - `creerRegistre(actions?)` : rend la liste complète des commandes fixes du registre. `actions`
//   est un dictionnaire facultatif `{ [id]: () => void }` (une action absente ne fait rien) ;
// - `commandesDisponibles(commandes, etat)` : ne garde que celles dont `disponible(etat)` est vrai ;
// - `raccourcisDuRegistre(commandes)` : rend `{ id, libelle, groupe, raccourci }[]` pour les
//   seules commandes du registre qui portent un raccourci (utilisé par la rubrique « Raccourcis »
//   et par la boîte d'aide `?`) ;
// - Dans `features/parametres/rubriques.ts` : `IDS_RUBRIQUES` porte `"raccourcis"`.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type GroupeCommande =
  "Navigation" | "Projet" | "Conversation" | "Support" | "Automatisation" | "Skills" | "Affichage";

interface EtatCommandes {
  projetOuvert: boolean;
  supportAffiche: boolean;
  tourEnCours: boolean;
  fileNonVide: boolean;
  aDernierMessage: boolean;
  versionSupport: number;
  nombreVersionsSupport: number;
  paletteOuverte: boolean;
}

interface Commande {
  id: string;
  libelle: string;
  groupe: GroupeCommande;
  motsCles: readonly string[];
  raccourci: string | null;
  disponible: (etat: EtatCommandes) => boolean;
  lancer: () => void;
}

interface EntreeRaccourci {
  id: string;
  libelle: string;
  groupe: GroupeCommande;
  raccourci: string;
}

interface ModuleRegistre {
  creerRegistre: (actions?: Partial<Record<string, () => void>>) => Commande[];
  commandesDisponibles: (commandes: readonly Commande[], etat: EtatCommandes) => Commande[];
  raccourcisDuRegistre: (commandes: readonly Commande[]) => EntreeRaccourci[];
}

const CHEMIN = "./registre";

async function charger(): Promise<ModuleRegistre> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleRegistre;
}

const ETAT_VIDE: EtatCommandes = {
  projetOuvert: false,
  supportAffiche: false,
  tourEnCours: false,
  fileNonVide: false,
  aDernierMessage: false,
  versionSupport: 0,
  nombreVersionsSupport: 0,
  paletteOuverte: false,
};

const ETAT_PROJET: EtatCommandes = {
  ...ETAT_VIDE,
  projetOuvert: true,
};

const ETAT_SUPPORT: EtatCommandes = {
  ...ETAT_PROJET,
  supportAffiche: true,
  versionSupport: 2,
  nombreVersionsSupport: 3,
};

// Les quatorze raccourcis du tableau « Raccourcis » de la spec 43 (forme canonique indépendante
// de la plateforme : `Mod` vaut `⌘` sur macOS et `Ctrl` sur Windows/Linux).
const RACCOURCIS_ATTENDUS = [
  "Mod+K",
  "Mod+,",
  "Mod+N",
  "Mod+Shift+N",
  "Mod+U",
  "Mod+.",
  "Mod+Shift+P",
  "Mod+Shift+F",
  "Mod+[",
  "Mod+]",
  "Mod+\\",
  "F6",
  "Shift+F6",
  "?",
];

// Identifiants stables des commandes fixes du registre (les trois premiers sont nommés par la spec).
const IDS_ATTENDUS = [
  "conversation.nouvelle",
  "source.deposer",
  "parametres.ouvrir",
  "palette.ouvrir",
  "raccourcis.aide",
  "navigation.zoneSuivante",
  "navigation.zonePrecedente",
  "projet.nouveau",
  "document.deposer",
  "conversation.arreter",
  "conversation.envoyerFile",
  "conversation.reprendreDernier",
  "support.pleinEcran",
  "support.telecharger",
  "support.modifierTextes",
  "support.preuves",
  "support.automatiser",
  "support.versionPrecedente",
  "support.versionSuivante",
  "affichage.replierBarre",
  "affichage.replierPanneau",
  "affichage.basculerEtapes",
];

describe("unicité des identifiants et des raccourcis du registre", () => {
  // Bug attrapé : deux commandes partagent un `id` (clés React en double, mauvaise action lancée).
  it("donne un id unique et non vide à chaque commande du registre", async () => {
    const { creerRegistre } = await charger();
    const commandes = creerRegistre();

    const ids = commandes.map((c) => c.id);
    expect(commandes.length).toBeGreaterThan(0);
    for (const commande of commandes) {
      expect(commande.id.trim()).not.toBe("");
      expect(commande.libelle.trim()).not.toBe("");
      expect(Array.isArray(commande.motsCles)).toBe(true);
      expect(typeof commande.disponible).toBe("function");
      expect(typeof commande.lancer).toBe("function");
    }
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toEqual(expect.arrayContaining(IDS_ATTENDUS));
  });

  // Bug attrapé : deux commandes portent le même raccourci (ex. `Mod+N` pris deux fois) et l'une
  // masque l'autre silencieusement.
  it("n'attribue chaque raccourci qu'à une seule commande et couvre le tableau de la spec", async () => {
    const { creerRegistre } = await charger();
    const commandes = creerRegistre();

    const raccourcis = commandes.map((c) => c.raccourci).filter((r): r is string => r !== null);

    expect(new Set(raccourcis).size).toBe(raccourcis.length);
    expect([...raccourcis].sort()).toEqual([...RACCOURCIS_ATTENDUS].sort());
  });

  // Bug attrapé : `lancer()` n'appelle pas l'action enregistrée, ou lève quand une action manque.
  it("déclenche l'action branchée pour l'id visé sans appeler les autres", async () => {
    const { creerRegistre } = await charger();
    const nouvelle = vi.fn();
    const parametres = vi.fn();
    const commandes = creerRegistre({
      "conversation.nouvelle": nouvelle,
      "parametres.ouvrir": parametres,
    });

    const cible = commandes.find((c) => c.id === "conversation.nouvelle");
    expect(cible).toBeDefined();
    cible?.lancer();

    expect(nouvelle).toHaveBeenCalledTimes(1);
    expect(parametres).not.toHaveBeenCalled();
    // Une commande sans action branchée ne lève pas.
    expect(() => commandes.find((c) => c.id === "source.deposer")?.lancer()).not.toThrow();
  });
});

describe("commandesDisponibles (filtrage selon l'état de l'interface)", () => {
  // Bug attrapé : sans projet ouvert, la palette propose « Déposer une source » ou « Nouvelle
  // conversation », qui échouent ou ne font rien.
  it("masque les commandes de projet, de conversation et de support quand aucun projet n'est ouvert", async () => {
    const { creerRegistre, commandesDisponibles } = await charger();
    const visibles = commandesDisponibles(creerRegistre(), ETAT_VIDE).map((c) => c.id);

    expect(visibles).toContain("parametres.ouvrir");
    expect(visibles).toContain("projet.nouveau");
    expect(visibles).toContain("raccourcis.aide");
    expect(visibles).toContain("affichage.replierBarre");
    expect(visibles).not.toContain("conversation.nouvelle");
    expect(visibles).not.toContain("source.deposer");
    expect(visibles).not.toContain("document.deposer");
    expect(visibles).not.toContain("support.pleinEcran");
    expect(visibles).not.toContain("support.preuves");
  });

  // Bug attrapé : sans support affiché, les commandes du support (plein écran, preuves, versions)
  // restent proposées dans la palette.
  it("masque les commandes du support quand aucun support n'est affiché", async () => {
    const { creerRegistre, commandesDisponibles } = await charger();
    const visibles = commandesDisponibles(creerRegistre(), ETAT_PROJET).map((c) => c.id);

    expect(visibles).toContain("conversation.nouvelle");
    expect(visibles).toContain("source.deposer");
    expect(visibles).toContain("document.deposer");
    expect(visibles).toContain("affichage.basculerEtapes");
    for (const id of [
      "support.pleinEcran",
      "support.telecharger",
      "support.modifierTextes",
      "support.preuves",
      "support.automatiser",
      "support.versionPrecedente",
      "support.versionSuivante",
      "affichage.replierPanneau",
    ]) {
      expect(visibles).not.toContain(id);
    }
  });

  // Bug attrapé : avec un support affiché, ses commandes restent cachées ou « Version précédente »
  // est proposée sur la v1 / « Version suivante » sur la dernière version.
  it("propose les commandes du support quand il est affiché et borne la navigation de version", async () => {
    const { creerRegistre, commandesDisponibles } = await charger();
    const registre = creerRegistre();

    const milieu = commandesDisponibles(registre, ETAT_SUPPORT).map((c) => c.id);
    expect(milieu).toContain("support.pleinEcran");
    expect(milieu).toContain("support.preuves");
    expect(milieu).toContain("support.telecharger");
    expect(milieu).toContain("support.modifierTextes");
    expect(milieu).toContain("support.automatiser");
    expect(milieu).toContain("support.versionPrecedente");
    expect(milieu).toContain("support.versionSuivante");
    expect(milieu).toContain("affichage.replierPanneau");

    const premiere = commandesDisponibles(registre, {
      ...ETAT_SUPPORT,
      versionSupport: 1,
      nombreVersionsSupport: 3,
    }).map((c) => c.id);
    expect(premiere).not.toContain("support.versionPrecedente");
    expect(premiere).toContain("support.versionSuivante");

    const derniere = commandesDisponibles(registre, {
      ...ETAT_SUPPORT,
      versionSupport: 3,
      nombreVersionsSupport: 3,
    }).map((c) => c.id);
    expect(derniere).toContain("support.versionPrecedente");
    expect(derniere).not.toContain("support.versionSuivante");
  });

  // Bug attrapé : « Arrêter le tour », « Envoyer la file » ou « Reprendre le dernier message »
  // proposés hors de leur contexte (file vide, aucun tour en cours, aucun message envoyé).
  it("conditionne arrêt du tour, envoi de la file et rappel du dernier message à l'état du fil", async () => {
    const { creerRegistre, commandesDisponibles } = await charger();
    const registre = creerRegistre();

    const calme = commandesDisponibles(registre, ETAT_PROJET).map((c) => c.id);
    expect(calme).not.toContain("conversation.arreter");
    expect(calme).not.toContain("conversation.envoyerFile");
    expect(calme).not.toContain("conversation.reprendreDernier");

    const enTour = commandesDisponibles(registre, {
      ...ETAT_PROJET,
      tourEnCours: true,
      fileNonVide: true,
    }).map((c) => c.id);
    expect(enTour).toContain("conversation.arreter");
    expect(enTour).not.toContain("conversation.envoyerFile");

    const fileEnAttente = commandesDisponibles(registre, {
      ...ETAT_PROJET,
      tourEnCours: false,
      fileNonVide: true,
      aDernierMessage: true,
    }).map((c) => c.id);
    expect(fileEnAttente).not.toContain("conversation.arreter");
    expect(fileEnAttente).toContain("conversation.envoyerFile");
    expect(fileEnAttente).toContain("conversation.reprendreDernier");
  });

  // Bug attrapé : la commande « Ouvrir la palette » se propose elle-même dans la palette ouverte.
  it("masque palette.ouvrir quand la palette est déjà ouverte", async () => {
    const { creerRegistre, commandesDisponibles } = await charger();
    const registre = creerRegistre();

    expect(commandesDisponibles(registre, ETAT_PROJET).map((c) => c.id)).toContain(
      "palette.ouvrir",
    );
    expect(
      commandesDisponibles(registre, { ...ETAT_PROJET, paletteOuverte: true }).map((c) => c.id),
    ).not.toContain("palette.ouvrir");
  });
});

describe("raccourcisDuRegistre et rubrique « Raccourcis » des Paramètres", () => {
  // Bug attrapé : la rubrique « Raccourcis » est codée en dur à part et diverge du registre
  // (raccourci manquant, raccourci en trop, ou libellé différent).
  it("liste exactement les commandes du registre qui portent un raccourci", async () => {
    const { creerRegistre, raccourcisDuRegistre } = await charger();
    const registre = creerRegistre();

    const liste = raccourcisDuRegistre(registre);
    const attendues = registre
      .filter((c) => c.raccourci !== null)
      .map(({ id, libelle, groupe, raccourci }) => ({ id, libelle, groupe, raccourci }));

    expect(liste).toEqual(attendues);
  });

  // Bug attrapé : `raccourcisDuRegistre` ignore son argument et renvoie une liste figée.
  it("reflète fidèlement toute modification du registre passé en entrée", async () => {
    const { raccourcisDuRegistre } = await charger();
    const essai: Commande[] = [
      {
        id: "essai.avec",
        libelle: "Action avec touche",
        groupe: "Navigation",
        motsCles: [],
        raccourci: "Mod+J",
        disponible: () => true,
        lancer: () => {},
      },
      {
        id: "essai.sans",
        libelle: "Action sans touche",
        groupe: "Navigation",
        motsCles: [],
        raccourci: null,
        disponible: () => true,
        lancer: () => {},
      },
    ];

    expect(raccourcisDuRegistre(essai)).toEqual([
      { id: "essai.avec", libelle: "Action avec touche", groupe: "Navigation", raccourci: "Mod+J" },
    ]);
  });

  // Bug attrapé : la rubrique « Raccourcis » manque dans `IDS_RUBRIQUES`, ouvrir les Paramètres
  // dessus par lien direct ou depuis la palette retombe silencieusement sur la première rubrique.
  it("déclare la rubrique « raccourcis » dans IDS_RUBRIQUES (groupe Harnais)", () => {
    const ids = (rubriques as unknown as Record<string, unknown>).IDS_RUBRIQUES;
    expect(Array.isArray(ids)).toBe(true);
    expect(ids).toContain("raccourcis");
  });
});
