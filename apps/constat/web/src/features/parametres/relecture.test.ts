// Spec 20 : relecture par champ d'une proposition de l'assistant `documenter`.
// Module attendu : `./relecture`, fonctions pures.
// - `champsARelire(contrat, proposition)` : un champ par valeur proposée, dans l'ordre (titre,
//   description, grain, puis colonnes dans l'ordre de la proposition et libelle, description,
//   unite). Forme : { chemin, actuel, propose, coche } ; chemin "titre" ou
//   "colonnes.<nom>.<champ>" (comme `champsModifies` de `./donnees`). `coche` vaut vrai
//   seulement si la valeur actuelle est vide.
// - `appliquerSelection(contrat, champs)` : le contrat à envoyer à `definir_contrat`, où seuls
//   les champs cochés prennent la valeur proposée ; le contrat reçu n'est pas modifié.
import { describe, expect, it } from "vitest";
import { appliquerSelection, avecChoix, champsARelire, decouperChemin } from "./relecture";

const contrat = {
  table: "ventes",
  titre: "Ventes 2026",
  description: "",
  grain: "",
  proprietaire: "Équipe ventes",
  origine: "",
  fraicheur: "",
  colonnes_retirees: [],
  colonnes: [
    {
      nom: "ville",
      libelle: "",
      description: "",
      role: "dimension",
      unite: "",
      agregation: "aucune",
      sensible: false,
    },
    {
      nom: "ca",
      libelle: "CA",
      description: "",
      role: "mesure",
      unite: "k€",
      agregation: "somme",
      sensible: false,
    },
  ],
};

const proposition = {
  titre: "Ventes mensuelles",
  description: "Chiffre d'affaires des magasins.",
  grain: "une ligne = une ville pour un mois",
  colonnes: [
    { nom: "ville", libelle: "Ville", description: "Ville du magasin.", unite: "" },
    { nom: "ca", libelle: "Chiffre d'affaires", description: "CA hors taxes.", unite: "€" },
  ],
};

function champ(champs: ReturnType<typeof champsARelire>, chemin: string) {
  const trouve = champs.find((c) => c.chemin === chemin);
  if (!trouve) throw new Error(`champ absent : ${chemin}`);
  return trouve;
}

describe("champsARelire", () => {
  // Bug attrapé : la proposition écrase une saisie de l'utilisateur parce que tout est coché.
  it("décoche par défaut un champ déjà rempli par l'utilisateur", () => {
    const champs = champsARelire(contrat, proposition);

    expect(champ(champs, "titre")).toEqual({
      chemin: "titre",
      actuel: "Ventes 2026",
      propose: "Ventes mensuelles",
      coche: false,
    });
    expect(champ(champs, "colonnes.ca.libelle").coche).toBe(false);
    expect(champ(champs, "colonnes.ca.unite").coche).toBe(false);
  });

  // Bug attrapé : rien n'est coché, et l'utilisateur doit tout cocher à la main.
  it("coche par défaut un champ vide", () => {
    const champs = champsARelire(contrat, proposition);

    expect(champ(champs, "description").coche).toBe(true);
    expect(champ(champs, "grain").coche).toBe(true);
    expect(champ(champs, "colonnes.ville.libelle")).toEqual({
      chemin: "colonnes.ville.libelle",
      actuel: "",
      propose: "Ville",
      coche: true,
    });
    expect(champ(champs, "colonnes.ca.description").coche).toBe(true);
  });

  // Bug attrapé : un champ que l'assistant ne propose pas (rôle, propriétaire) apparaît
  // dans la relecture et peut être écrasé.
  it("ne montre que les champs proposés", () => {
    const chemins = champsARelire(contrat, proposition).map((c) => c.chemin);

    expect(chemins).toEqual([
      "titre",
      "description",
      "grain",
      "colonnes.ville.libelle",
      "colonnes.ville.description",
      "colonnes.ville.unite",
      "colonnes.ca.libelle",
      "colonnes.ca.description",
      "colonnes.ca.unite",
    ]);
  });

  // Bug attrapé : une proposition partielle (sans grain, une seule colonne) fait planter la
  // relecture ou invente des champs vides à appliquer.
  it("accepte une proposition partielle", () => {
    const partielle = {
      titre: "Ventes mensuelles",
      colonnes: [{ nom: "ville", libelle: "Ville" }],
    };

    const chemins = champsARelire(contrat, partielle).map((c) => c.chemin);

    expect(chemins).toEqual(["titre", "colonnes.ville.libelle"]);
  });
});

describe("appliquerSelection", () => {
  // Bug attrapé : la sélection est ignorée et toute la proposition est appliquée.
  it("n'applique que les champs cochés", () => {
    const champs = champsARelire(contrat, proposition).map((c) =>
      c.chemin === "grain" ? { ...c, coche: false } : c,
    );

    const resultat = appliquerSelection(contrat, champs);

    expect(resultat.titre).toBe("Ventes 2026"); // déjà rempli : décoché par défaut
    expect(resultat.description).toBe("Chiffre d'affaires des magasins.");
    expect(resultat.grain).toBe(""); // décoché à la main
    const ville = resultat.colonnes.find((c) => c.nom === "ville");
    const ca = resultat.colonnes.find((c) => c.nom === "ca");
    expect(ville?.libelle).toBe("Ville");
    expect(ca?.libelle).toBe("CA");
    expect(ca?.unite).toBe("k€");
    expect(ca?.description).toBe("CA hors taxes.");
  });

  // Bug attrapé : un champ coché par l'utilisateur, même déjà rempli, n'est pas appliqué.
  it("applique un champ déjà rempli si l'utilisateur le coche", () => {
    const champs = champsARelire(contrat, proposition).map((c) =>
      c.chemin === "colonnes.ca.libelle" ? { ...c, coche: true } : c,
    );

    const resultat = appliquerSelection(contrat, champs);

    expect(resultat.colonnes.find((c) => c.nom === "ca")?.libelle).toBe("Chiffre d'affaires");
  });

  // Bug attrapé : rien de coché envoie quand même la proposition, ou perd des champs hors
  // relecture (rôle, sensible, propriétaire).
  it("sans champ coché rend le contrat inchangé", () => {
    const champs = champsARelire(contrat, proposition).map((c) => ({ ...c, coche: false }));

    expect(appliquerSelection(contrat, champs)).toEqual(contrat);
  });

  // Bug attrapé : le contrat affiché est modifié en place, et « Annuler » ne rétablit rien.
  it("ne modifie pas le contrat reçu", () => {
    const avant = structuredClone(contrat);

    appliquerSelection(contrat, champsARelire(contrat, proposition));

    expect(contrat).toEqual(avant);
  });

  // Bug attrapé : un titre `null` du contrat n'est pas vide pour la relecture, donc décoché.
  it("coche un titre, une description ou un grain à null", () => {
    const sansTitre = { ...contrat, titre: null, description: null, grain: null } as never;

    const champs = champsARelire(sansTitre, proposition);

    expect(champ(champs, "titre")).toMatchObject({ actuel: "", coche: true });
    expect(champ(champs, "description").coche).toBe(true);
    expect(champ(champs, "grain").coche).toBe(true);
  });
});

describe("avecChoix", () => {
  const relus = (c: typeof contrat, choix: Parameters<typeof avecChoix>[1]) =>
    Object.fromEntries(
      avecChoix(champsARelire(c, proposition), choix).map((c) => [c.chemin, c.coche]),
    );

  // Bug attrapé : « Appliquer la sélection » écrase un champ rempli après la proposition.
  it("décoche un champ rempli depuis, même coché à la main", () => {
    const rempli = { ...contrat, titre: "Autre", grain: "une vente" };
    const choix = { titre: { actuel: "Ventes 2026", coche: true } };
    expect(relus(rempli, choix)).toMatchObject({ titre: false, grain: false, description: true });
  });

  it("garde le choix fait à la main sur un champ inchangé", () => {
    const choix = {
      titre: { actuel: "Ventes 2026", coche: true },
      grain: { actuel: "", coche: false },
    };
    expect(relus({ ...contrat, description: "Écrite" }, choix)).toMatchObject({
      titre: true,
      grain: false,
      description: false,
    });
  });

  // Bug attrapé : une proposition refusée revient cochée parce que le champ a été vidé.
  it("ne recoche jamais une case décochée à la main", () => {
    const choix = { titre: { actuel: "Ventes 2026", coche: false } };
    expect(relus({ ...contrat, titre: "" }, choix)).toMatchObject({ titre: false });
  });
});

describe("colonne dont le nom contient un point", () => {
  const colonne = (nom: string) => ({
    nom,
    libelle: "",
    description: "",
    role: "mesure",
    unite: "",
    agregation: "somme",
    sensible: false,
  });

  // Bug attrapé : `colonnes.prix.ht.unite` découpé sur « . » écrit dans la colonne `ht`.
  it("applique la proposition à la colonne prix.ht", () => {
    const base = { ...contrat, colonnes: [colonne("prix.ht")] };
    const champs = champsARelire(base, {
      colonnes: [{ nom: "prix.ht", unite: "€" }],
    });

    expect(champs[0]?.chemin).toBe("colonnes.prix.ht.unite");
    expect(appliquerSelection(base, champs).colonnes[0]?.unite).toBe("€");
  });

  // Bug attrapé : `prix` et `prix.ht` se confondent, la proposition va dans la mauvaise colonne.
  it("distingue prix et prix.ht", () => {
    const base = { ...contrat, colonnes: [colonne("prix"), colonne("prix.ht")] };
    const champs = champsARelire(base, {
      colonnes: [
        { nom: "prix", unite: "k€" },
        { nom: "prix.ht", unite: "€" },
      ],
    });

    const resultat = appliquerSelection(base, champs);

    expect(resultat.colonnes.map((c) => c.unite)).toEqual(["k€", "€"]);
  });

  it("découpe un chemin au dernier point", () => {
    expect(decouperChemin("colonnes.prix.ht.unite")).toEqual({ nom: "prix.ht", champ: "unite" });
    expect(decouperChemin("titre")).toBeNull();
  });
});
