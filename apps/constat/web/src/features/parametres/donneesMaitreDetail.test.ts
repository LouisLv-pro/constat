import { describe, expect, it, vi } from "vitest";
import type { ColonneContrat, ColonneProfil, Contrat, Polarite, Profil } from "@/lib/projets";

// Spec 48 : rubrique Données en maître-détail (pastilles, filtre des colonnes, et modèle
// d'enregistrement unique où la polarité attend « Enregistrer »).
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur
// `features/parametres/donneesMaitreDetail.ts` :
// - `PastilleColonne = "a_confirmer" | "sensible" | "a_documenter" | "alerte"` ;
// - `FiltreColonnes = "tout" | "a_confirmer" | "a_documenter" | "sensibles"` ;
// - `pastillesColonne(colonne, profil?)` : les pastilles portées par la colonne :
//   * `"a_confirmer"` : au moins un champ dans `colonne.origines` d'origine autre qu'`utilisateur` ;
//   * `"sensible"` : `colonne.sensible === true` ;
//   * `"a_documenter"` : `libelle` ou `description` vide (après trim) ;
//   * `"alerte"` : `profil?.alertes` non vide (spec 39) ;
// - `filtrerColonnes(colonnes, profils, filtre)` : filtre les colonnes selon `FiltreColonnes`,
//   dans leur ordre initial ;
// - `creerBrouillonSource(contrat, profil)` : brouillon combinant le contrat et les polarités des
//   colonnes numériques (`{ contrat, polarites }`) ;
// - `modifierPolariteBrouillon(brouillon, colonne, polarite)` : rend un nouveau brouillon sans
//   modifier l'entrée ni appeler le serveur ;
// - `polaritesModifiees(initial, brouillon)` : liste des `{ colonne, polarite }` qui diffèrent ;
// - `estModifieSource(initial, brouillon)` : vrai si un champ du contrat ou une polarité a changé ;
// - `enregistrerBrouillonSource(initial, brouillon, actions)` : n'appelle `definirContrat` que si
//   le contrat a changé, et `definirPolarite` que pour les colonnes dont la polarité a changé.
//
// Chargé par import dynamique sur chemin variable : tant que le module manque, chaque test échoue
// à l'exécution sans casser `tsc`.

type PastilleColonne = "a_confirmer" | "sensible" | "a_documenter" | "alerte";
type FiltreColonnes = "tout" | "a_confirmer" | "a_documenter" | "sensibles";

interface BrouillonSource {
  contrat: Contrat;
  polarites: Record<string, Polarite | null>;
}

interface ChangementPolarite {
  colonne: string;
  polarite: Polarite;
}

interface ActionsEnregistrementSource {
  definirContrat: (contrat: Contrat) => Promise<unknown>;
  definirPolarite: (colonne: string, polarite: Polarite) => Promise<unknown>;
}

interface ModuleDonneesMaitreDetail {
  pastillesColonne: (colonne: ColonneContrat, profil?: ColonneProfil) => PastilleColonne[];
  filtrerColonnes: (
    colonnes: readonly ColonneContrat[],
    profils: readonly ColonneProfil[],
    filtre: FiltreColonnes,
  ) => ColonneContrat[];
  creerBrouillonSource: (contrat: Contrat, profil: Profil) => BrouillonSource;
  modifierPolariteBrouillon: (
    brouillon: BrouillonSource,
    colonne: string,
    polarite: Polarite,
  ) => BrouillonSource;
  polaritesModifiees: (
    initial: BrouillonSource,
    brouillon: BrouillonSource,
  ) => ChangementPolarite[];
  estModifieSource: (initial: BrouillonSource, brouillon: BrouillonSource) => boolean;
  enregistrerBrouillonSource: (
    initial: BrouillonSource,
    brouillon: BrouillonSource,
    actions: ActionsEnregistrementSource,
  ) => Promise<void>;
}

const CHEMIN = "./donneesMaitreDetail";

async function charger(): Promise<ModuleDonneesMaitreDetail> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleDonneesMaitreDetail;
}

const COLONNES_CONTRAT: ColonneContrat[] = [
  {
    nom: "ca",
    libelle: "Chiffre d'affaires",
    description: "Montant HT facturé",
    role: "mesure",
    unite: "€",
    agregation: "somme",
    sensible: false,
    additivite: "additive",
    origines: {
      role: "utilisateur",
      agregation: "utilisateur",
      additivite: "utilisateur",
      sensible: "utilisateur",
    },
  },
  {
    nom: "stock",
    libelle: "Stock",
    description: "",
    role: "mesure",
    unite: "unités",
    agregation: "somme",
    sensible: false,
    additivite: "semi_additive",
    non_additive_sur: "date",
    origines: {
      role: "utilisateur",
      agregation: "regle",
      additivite: "regle",
      sensible: "utilisateur",
    },
  },
  {
    nom: "email",
    libelle: "",
    description: "Adresse de contact",
    role: "identifiant",
    unite: "",
    agregation: "aucune",
    sensible: true,
    origines: {
      role: "utilisateur",
      agregation: "utilisateur",
      sensible: "utilisateur",
    },
  },
  {
    nom: "statut_fixe",
    libelle: "Statut",
    description: "Toujours actif dans le fichier",
    role: "dimension",
    unite: "",
    agregation: "aucune",
    sensible: false,
    origines: {
      role: "jev",
      agregation: "utilisateur",
      sensible: "utilisateur",
    },
  },
];

const COLONNES_PROFIL: ColonneProfil[] = [
  {
    nom: "ca",
    type: "nombre",
    manquants: 0,
    distincts: 12,
    polarite: "HIGHER_IS_BETTER",
    polarite_a_confirmer: false,
  },
  {
    nom: "stock",
    type: "nombre",
    manquants: 0,
    distincts: 8,
    polarite: "NEUTRAL_CATEGORICAL",
    polarite_a_confirmer: true,
  },
  {
    nom: "email",
    type: "texte",
    manquants: 0,
    distincts: 12,
  },
  {
    nom: "statut_fixe",
    type: "texte",
    manquants: 0,
    distincts: 1,
    alertes: ["constante"],
  },
];

function contratExemple(): Contrat {
  return {
    table: "ventes",
    cle: ["email"],
    origine_cle: "utilisateur",
    titre: "Ventes",
    description: "",
    grain: "",
    proprietaire: "",
    origine: "",
    fraicheur: "",
    colonnes_retirees: [],
    colonnes: structuredClone(COLONNES_CONTRAT),
  };
}

function profilExemple(): Profil {
  return {
    table: "ventes",
    fichier: "ventes.csv",
    lignes: 12,
    colonnes: structuredClone(COLONNES_PROFIL),
  };
}

describe("pastilles de la liste des colonnes", () => {
  // Bug attrapé : une pastille manque, ou une colonne confirmée et documentée porte encore une
  // pastille parasite.
  it("pose exactement les pastilles attendues sur chaque colonne", async () => {
    const { pastillesColonne } = await charger();

    // Confirmée, documentée, non sensible, sans alerte : aucune pastille.
    expect(pastillesColonne(COLONNES_CONTRAT[0]!, COLONNES_PROFIL[0])).toEqual([]);
    // Origine `regle` + description vide : à confirmer et à documenter.
    expect(pastillesColonne(COLONNES_CONTRAT[1]!, COLONNES_PROFIL[1])).toEqual(
      expect.arrayContaining(["a_confirmer", "a_documenter"]),
    );
    expect(pastillesColonne(COLONNES_CONTRAT[1]!, COLONNES_PROFIL[1])).toHaveLength(2);
    // Sensible + libellé vide : sensible et à documenter (mais pas à confirmer : tout est utilisateur).
    expect(pastillesColonne(COLONNES_CONTRAT[2]!, COLONNES_PROFIL[2])).toEqual(
      expect.arrayContaining(["sensible", "a_documenter"]),
    );
    expect(pastillesColonne(COLONNES_CONTRAT[2]!, COLONNES_PROFIL[2])).not.toContain("a_confirmer");
    // Origine `jev` + alerte `constante` (spec 39) : à confirmer et alerte.
    expect(pastillesColonne(COLONNES_CONTRAT[3]!, COLONNES_PROFIL[3])).toEqual(
      expect.arrayContaining(["a_confirmer", "alerte"]),
    );
    expect(pastillesColonne(COLONNES_CONTRAT[3]!, COLONNES_PROFIL[3])).toHaveLength(2);
  });

  // Bug attrapé : un libellé composé uniquement d'espaces passe pour documenté.
  it("marque « à documenter » si le libellé ou la description ne contient que des espaces", async () => {
    const { pastillesColonne } = await charger();
    const espaces: ColonneContrat = { ...COLONNES_CONTRAT[0]!, libelle: "   " };

    expect(pastillesColonne(espaces, COLONNES_PROFIL[0])).toEqual(["a_documenter"]);
  });
});

describe("filtre de la liste des colonnes", () => {
  // Bug attrapé : le filtre « à confirmer » inclut des colonnes confirmées par l'utilisateur ou
  // rate les origines autres que `regle` (`jev`, `assistant`, `import`).
  it("le filtre « à confirmer » ne garde que les colonnes d'origine autre qu'utilisateur", async () => {
    const { filtrerColonnes } = await charger();

    const filtrees = filtrerColonnes(COLONNES_CONTRAT, COLONNES_PROFIL, "a_confirmer");

    expect(filtrees.map((c) => c.nom)).toEqual(["stock", "statut_fixe"]);
  });

  // Bug attrapé : les filtres « tout », « à documenter » et « sensibles » renvoient les mauvaises
  // colonnes ou cassent l'ordre de la source.
  it("applique les filtres « tout », « à documenter » et « sensibles » dans l'ordre de la source", async () => {
    const { filtrerColonnes } = await charger();

    expect(filtrerColonnes(COLONNES_CONTRAT, COLONNES_PROFIL, "tout").map((c) => c.nom)).toEqual([
      "ca",
      "stock",
      "email",
      "statut_fixe",
    ]);
    expect(
      filtrerColonnes(COLONNES_CONTRAT, COLONNES_PROFIL, "a_documenter").map((c) => c.nom),
    ).toEqual(["stock", "email"]);
    expect(
      filtrerColonnes(COLONNES_CONTRAT, COLONNES_PROFIL, "sensibles").map((c) => c.nom),
    ).toEqual(["email"]);
  });
});

describe("un seul modèle d'enregistrement : polarité différée jusqu'à « Enregistrer »", () => {
  // Bug attrapé : la polarité appelle `definir_polarite` tout de suite au changement (ancien
  // comportement de la spec 08), au lieu d'attendre « Enregistrer ».
  it("changer la polarité met à jour le brouillon sans rien appeler avant « Enregistrer »", async () => {
    const {
      creerBrouillonSource,
      modifierPolariteBrouillon,
      polaritesModifiees,
      estModifieSource,
    } = await charger();
    const definirContrat = vi.fn(() => Promise.resolve());
    const definirPolarite = vi.fn(() => Promise.resolve());
    const initial = creerBrouillonSource(contratExemple(), profilExemple());

    const modifie = modifierPolariteBrouillon(initial, "ca", "LOWER_IS_BETTER");

    expect(definirContrat).not.toHaveBeenCalled();
    expect(definirPolarite).not.toHaveBeenCalled();
    expect(initial.polarites.ca).toBe("HIGHER_IS_BETTER"); // brouillon initial non muté
    expect(modifie.polarites.ca).toBe("LOWER_IS_BETTER");
    expect(estModifieSource(initial, modifie)).toBe(true);
    expect(polaritesModifiees(initial, modifie)).toEqual([
      { colonne: "ca", polarite: "LOWER_IS_BETTER" },
    ]);
  });

  // Bug attrapé : revenir à la polarité de départ laisse le bouton « Enregistrer » actif et pose
  // un faux point de brouillon dans le rail.
  it("revenir à la polarité initiale efface la modification", async () => {
    const { creerBrouillonSource, modifierPolariteBrouillon, estModifieSource } = await charger();
    const initial = creerBrouillonSource(contratExemple(), profilExemple());
    const change = modifierPolariteBrouillon(initial, "ca", "LOWER_IS_BETTER");

    const revenu = modifierPolariteBrouillon(change, "ca", "HIGHER_IS_BETTER");

    expect(estModifieSource(initial, revenu)).toBe(false);
  });

  // Bug attrapé : « Enregistrer » oublie d'envoyer les polarités changées, ou les envoie toutes
  // même pour les colonnes intactes, ou appelle `definirContrat` quand seule une polarité change.
  it("« Enregistrer » envoie seulement les polarités modifiées et le contrat s'il a changé", async () => {
    const { creerBrouillonSource, modifierPolariteBrouillon, enregistrerBrouillonSource } =
      await charger();
    const initial = creerBrouillonSource(contratExemple(), profilExemple());

    // Cas 1 : polarité seule changée.
    const polariteSeule = modifierPolariteBrouillon(initial, "ca", "LOWER_IS_BETTER");
    const definirContrat1 = vi.fn(() => Promise.resolve());
    const definirPolarite1 = vi.fn(() => Promise.resolve());
    await enregistrerBrouillonSource(initial, polariteSeule, {
      definirContrat: definirContrat1,
      definirPolarite: definirPolarite1,
    });
    expect(definirContrat1).not.toHaveBeenCalled();
    expect(definirPolarite1).toHaveBeenCalledTimes(1);
    expect(definirPolarite1).toHaveBeenCalledWith("ca", "LOWER_IS_BETTER");

    // Cas 2 : contrat et polarité changés ensemble.
    const lesDeux: BrouillonSource = {
      ...polariteSeule,
      contrat: { ...polariteSeule.contrat, titre: "Ventes mensuelles" },
    };
    const definirContrat2 = vi.fn(() => Promise.resolve());
    const definirPolarite2 = vi.fn(() => Promise.resolve());
    await enregistrerBrouillonSource(initial, lesDeux, {
      definirContrat: definirContrat2,
      definirPolarite: definirPolarite2,
    });
    expect(definirContrat2).toHaveBeenCalledTimes(1);
    expect(definirContrat2).toHaveBeenCalledWith(lesDeux.contrat);
    expect(definirPolarite2).toHaveBeenCalledTimes(1);
    expect(definirPolarite2).toHaveBeenCalledWith("ca", "LOWER_IS_BETTER");

    // Cas 3 : rien de changé -> aucun appel.
    const definirContrat3 = vi.fn(() => Promise.resolve());
    const definirPolarite3 = vi.fn(() => Promise.resolve());
    await enregistrerBrouillonSource(initial, initial, {
      definirContrat: definirContrat3,
      definirPolarite: definirPolarite3,
    });
    expect(definirContrat3).not.toHaveBeenCalled();
    expect(definirPolarite3).not.toHaveBeenCalled();
  });
});
