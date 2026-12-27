import { describe, expect, it } from "vitest";
import { IDS_RUBRIQUES } from "./rubriques";

// Spec 26 (interface) : la fiche d'une métrique, en logique pure. Le refus du serveur s'affiche
// dans la fiche sans la fermer ; une métrique `cassee` porte sa raison.
//
// Forme fixée par ces tests (la spec ne la nomme pas), module pur `metriques.ts` :
// - `raisonDeLaMetrique(metrique)` : la `raison` d'une métrique `cassee`, `null` pour une métrique
//   `valide` ;
// - `creerFiche(initiale, enregistrer)` : `{ brouillon(), modifier(champ, valeur), soumettre(),
//   etat() }`. `soumettre` ne lève jamais : il appelle `enregistrer(brouillon)` (une promesse) ;
//   un refus (promesse rejetée) laisse `etat().ouverte` vrai, pose `etat().erreur` au message du
//   refus et garde le brouillon saisi ; un succès ferme la fiche (`ouverte` faux, `erreur` null).
//   `enCours` est vrai tant que l'enregistrement n'a pas répondu : une seconde soumission
//   n'appelle pas `enregistrer` une seconde fois.
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

interface Metrique {
  id: string;
  libelle: string;
  table: string;
  expression: string;
  filtre: string;
  etat?: "valide" | "cassee";
  raison?: string;
}

interface EtatFiche {
  ouverte: boolean;
  erreur: string | null;
  enCours: boolean;
}

interface Fiche {
  brouillon: () => Metrique;
  modifier: (champ: keyof Metrique, valeur: string) => void;
  soumettre: () => Promise<void>;
  etat: () => EtatFiche;
}

interface ModuleMetriques {
  raisonDeLaMetrique: (metrique: Metrique) => string | null;
  creerFiche: (initiale: Metrique, enregistrer: (m: Metrique) => Promise<unknown>) => Fiche;
}

const CHEMIN = "./metriques";

async function charger(): Promise<ModuleMetriques> {
  const module = (await import(/* @vite-ignore */ CHEMIN)) as Partial<ModuleMetriques>;
  return module as ModuleMetriques;
}

function ca_net(): Metrique {
  return {
    id: "ca_net",
    libelle: "CA net",
    table: "ventes",
    expression: "sum(montant_ht)",
    filtre: "statut = 'livree'",
  };
}

describe("raisonDeLaMetrique", () => {
  it("rend la raison d'une métrique cassée", async () => {
    // Bug attrapé : la fiche d'une métrique cassée n'explique rien (l'utilisateur ne sait pas
    // quelle colonne a disparu).
    const { raisonDeLaMetrique } = await charger();

    const cassee: Metrique = {
      ...ca_net(),
      etat: "cassee",
      raison: "colonne montant_ht absente de ventes",
    };

    expect(raisonDeLaMetrique(cassee)).toBe("colonne montant_ht absente de ventes");
  });

  it("ne rend aucune raison pour une métrique valide", async () => {
    // Bug attrapé : une raison périmée affichée sur une métrique réparée.
    const { raisonDeLaMetrique } = await charger();

    expect(raisonDeLaMetrique({ ...ca_net(), etat: "valide", raison: "" })).toBeNull();
    expect(raisonDeLaMetrique({ ...ca_net(), etat: "valide", raison: "reste d'avant" })).toBeNull();
  });
});

describe("creerFiche", () => {
  it("affiche la raison d'un refus sans fermer le formulaire ni perdre la saisie", async () => {
    // Bug attrapé : la fiche se ferme sur l'échec (la saisie est perdue), ou le refus est avalé,
    // ou `soumettre` lève et laisse une promesse rejetée non traitée.
    const { creerFiche } = await charger();
    const refus = new Error("Métrique ca_net : sous-requête interdite dans l'expression.");
    const fiche = creerFiche(ca_net(), () => Promise.reject(refus));
    fiche.modifier("expression", "sum(montant_ht) / (SELECT 1)");

    await fiche.soumettre();

    expect(fiche.etat()).toEqual({ ouverte: true, erreur: refus.message, enCours: false });
    expect(fiche.brouillon().expression).toBe("sum(montant_ht) / (SELECT 1)");
  });

  it("garde un message pour un refus qui n'est pas une Error", async () => {
    // Bug attrapé : `erreur` reste nul quand le rejet est un texte : le refus passe en silence.
    const { creerFiche } = await charger();
    const fiche = creerFiche(ca_net(), () => Promise.reject("délai dépassé"));

    await fiche.soumettre();

    expect(fiche.etat().ouverte).toBe(true);
    expect(fiche.etat().erreur).toBeTruthy();
  });

  it("ferme la fiche et efface l'erreur après un enregistrement réussi", async () => {
    // Bug attrapé : l'ancien message de refus reste affiché après la correction, ou la fiche
    // reste ouverte après un succès.
    const { creerFiche } = await charger();
    let reponses = [new Error("refus"), null];
    const enregistrer = vi_resultat(() => {
      const suivante = reponses[0];
      reponses = reponses.slice(1);
      return suivante instanceof Error ? Promise.reject(suivante) : Promise.resolve(suivante);
    });
    const fiche = creerFiche(ca_net(), enregistrer.appeler);
    await fiche.soumettre();
    expect(fiche.etat().erreur).toBe("refus");

    fiche.modifier("expression", "sum(montant_ttc)");
    await fiche.soumettre();

    expect(fiche.etat()).toEqual({ ouverte: false, erreur: null, enCours: false });
    expect(enregistrer.recus()).toHaveLength(2);
    expect(enregistrer.recus()[1]?.expression).toBe("sum(montant_ttc)");
  });

  it("n'appelle pas deux fois l'enregistrement tant que le premier n'a pas répondu", async () => {
    // Bug attrapé : double clic sur « Enregistrer » : deux écritures de la liste entière.
    const { creerFiche } = await charger();
    let finir: () => void = () => {};
    const enregistrer = vi_resultat(
      () =>
        new Promise<void>((resolve) => {
          finir = resolve;
        }),
    );
    const fiche = creerFiche(ca_net(), enregistrer.appeler);

    const premiere = fiche.soumettre();
    const seconde = fiche.soumettre();

    expect(fiche.etat().enCours).toBe(true);
    finir();
    await Promise.all([premiere, seconde]);
    expect(enregistrer.recus()).toHaveLength(1);
    expect(fiche.etat().enCours).toBe(false);
  });
});

describe("rubriques des Paramètres", () => {
  it("place « metriques » juste après « glossaire »", () => {
    // Bug attrapé : rubrique ajoutée en fin de rail (la spec la place après Glossaire, dans le
    // groupe Projet).
    const ids = [...IDS_RUBRIQUES] as string[];

    expect(ids).toContain("metriques");
    expect(ids.indexOf("metriques")).toBe(ids.indexOf("glossaire") + 1);
  });
});

// Un enregistreur qui note ce qu'il reçoit (sans dépendance de test de plus).
function vi_resultat(reponse: () => Promise<unknown>) {
  const recus: Metrique[] = [];
  return {
    appeler: (m: Metrique) => {
      recus.push({ ...m });
      return reponse();
    },
    recus: () => recus,
  };
}
