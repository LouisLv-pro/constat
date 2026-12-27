import { describe, expect, it } from "vitest";
import {
  adressesDepuisTexte,
  ajouterAdresse,
  avertissementContraste,
  contraste,
  peutLireAussi,
  policeSure,
  fusionnerRoles,
  problemeRoles,
  rolesAComposer,
  rolesInitiaux,
} from "./marqueLiens";

const vides = { primaire: null, fond: null, texte: null, accent: null, titres: null, corps: null };

const complets = {
  primaire: "#0B3D91",
  fond: "#FFFFFF",
  texte: "#111111",
  accent: null,
  titres: "Inter",
  corps: "Inter",
};

describe("adressesDepuisTexte", () => {
  // Bug attrapé : une adresse saisie deux fois est envoyée deux fois (et compte deux fois au plafond).
  it("sépare par ligne, espace ou virgule et retire les doublons", () => {
    expect(adressesDepuisTexte("https://a.fr, https://b.fr\nhttps://a.fr  \n")).toEqual([
      "https://a.fr",
      "https://b.fr",
    ]);
  });
});

describe("ajouterAdresse", () => {
  it("n'ajoute pas une adresse déjà présente", () => {
    expect(ajouterAdresse(["https://a.fr"], "https://a.fr")).toEqual(["https://a.fr"]);
    expect(ajouterAdresse(["https://a.fr"], "https://a.fr/s.css")).toEqual([
      "https://a.fr",
      "https://a.fr/s.css",
    ]);
  });
});

describe("contraste", () => {
  // Bug attrapé : formule WCAG fausse, l'affichage diverge de celui de l'agent.
  it("vaut 21 pour du noir sur du blanc et 4,54 pour #767676", () => {
    expect(contraste("#000000", "#FFFFFF")).toBe(21);
    expect(contraste("#767676", "#FFFFFF")).toBe(4.54);
  });

  it("est nul sans couleur lisible", () => {
    expect(contraste(null, "#FFFFFF")).toBeNull();
    expect(contraste("bleu", "#FFFFFF")).toBeNull();
  });
});

describe("avertissementContraste", () => {
  // Bug attrapé : seuil fixé à 3, ou avertissement sur un contraste suffisant.
  it("avertit sous 4,5 seulement", () => {
    expect(avertissementContraste(4.48)).toContain("4,48");
    expect(avertissementContraste(4.5)).toBeNull();
    expect(avertissementContraste(null)).toBeNull();
  });
});

describe("rolesInitiaux", () => {
  // Bug attrapé : une chaîne vide de la proposition est prise pour une valeur choisie.
  it("garde la proposition et rend null pour un rôle vide", () => {
    const roles = rolesInitiaux({ ...vides, primaire: "#0B3D91", accent: "" });
    expect(roles.primaire).toBe("#0B3D91");
    expect(roles.accent).toBeNull();
  });
});

describe("fusionnerRoles", () => {
  // Bug attrapé : un rôle laissé null par l'assistant efface le choix déjà fait.
  it("garde le rôle actuel quand la proposition le laisse null, vide ou absent", () => {
    const actuels = { ...vides, primaire: "#0B3D91", fond: "#FFFFFF", texte: "#111111" };
    const roles = fusionnerRoles(actuels, {
      ...vides,
      primaire: "#C00000",
      fond: null,
      texte: "",
      accent: "#F90000",
    });
    expect(roles.primaire).toBe("#C00000");
    expect(roles.fond).toBe("#FFFFFF");
    expect(roles.texte).toBe("#111111");
    expect(roles.accent).toBe("#F90000");
    expect(roles.titres).toBeNull();
  });
});

describe("problemeRoles", () => {
  // Bug attrapé : « Enregistrer » part sans primaire.
  it("exige un primaire lisible", () => {
    expect(problemeRoles(vides)).toContain("primaire");
    expect(problemeRoles({ ...complets, primaire: null })).toContain("primaire");
    expect(problemeRoles({ ...complets, fond: "#12" })).toContain("fond");
  });

  it("n'autorise pas l'enregistrement avec la seule couleur primaire", () => {
    expect(problemeRoles({ ...vides, primaire: "#0B3D91" })).not.toBeNull();
  });

  it.each(["fond", "texte", "titres", "corps"] as const)(
    "signale le rôle %s absent, exigé par le serveur",
    (role) => {
      expect(problemeRoles({ ...complets, [role]: null })).toContain(role);
    },
  );

  it("accepte des rôles complets, accent facultatif compris", () => {
    expect(problemeRoles(complets)).toBeNull();
  });
});

describe("peutLireAussi", () => {
  // Bug attrapé : « Lire aussi » sur un lien relatif échoue toujours.
  it("n'accepte que les adresses http et https", () => {
    expect(peutLireAussi("https://a.fr/style.css")).toBe(true);
    expect(peutLireAussi("http://a.fr")).toBe(true);
    expect(peutLireAussi("/style.css")).toBe(false);
    expect(peutLireAussi("css/site.css")).toBe(false);
    expect(peutLireAussi("//cdn.fr/a.css")).toBe(false);
  });
});

describe("rolesAComposer", () => {
  // Bug attrapé : un accent vide est envoyé et refusé comme illisible.
  it("retire les rôles vides", () => {
    expect(rolesAComposer({ ...vides, primaire: "#0B3D91", corps: "Inter" })).toEqual({
      primaire: "#0B3D91",
      corps: "Inter",
    });
  });
});

describe("policeSure", () => {
  // Bug attrapé : un nom de police venu d'un site s'injecte dans le style de l'aperçu.
  it("refuse un nom à caractères interdits", () => {
    expect(policeSure("Montserrat")).toContain("Montserrat");
    expect(policeSure("Inter; } body { color: red")).toBeUndefined();
  });
});
