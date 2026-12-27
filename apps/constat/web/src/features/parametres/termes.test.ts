import { describe, expect, it } from "vitest";
import type { TermeGlossaire } from "@/lib/projets";
import { remplacerOuAjouter } from "./formulaires";
import { enBrouillon, rangDuTerme, termeEnregistre } from "./termes";

const lie: TermeGlossaire = {
  terme: "CA net",
  definition: "Chiffre d'affaires hors remises",
  synonymes: ["revenu"],
  formule: "ht - remises",
  colonnes: ["ventes.montant"],
  metrique: "ca_net",
};

describe("termes du glossaire", () => {
  it("modifier un terme lié à une métrique conserve le lien", () => {
    const brouillon = { ...enBrouillon(lie), definition: "Nouvelle définition" };
    const envoye = termeEnregistre(lie, brouillon);
    expect(envoye.metrique).toBe("ca_net");
    expect(envoye.definition).toBe("Nouvelle définition");
  });

  it("garde un champ inconnu du terme d'origine", () => {
    const origine = { ...lie, futur: 3 } as TermeGlossaire;
    const envoye = termeEnregistre(origine, enBrouillon(origine)) as Record<string, unknown>;
    expect(envoye.futur).toBe(3);
  });

  it("un terme sans métrique n'en gagne pas", () => {
    const sans: TermeGlossaire = { ...lie };
    delete sans.metrique;
    expect("metrique" in termeEnregistre(sans, enBrouillon(sans))).toBe(false);
  });
});

describe("terme modifié, retrouvé dans la liste relue", () => {
  const terme = (nom: string, definition = ""): TermeGlossaire => ({
    ...lie,
    terme: nom,
    definition,
  });
  const [alpha, beta, gamma] = [terme("Alpha"), terme("Beta"), terme("Gamma")];
  const enregistrer = (relue: TermeGlossaire[], lu: TermeGlossaire, nouveau: TermeGlossaire) =>
    remplacerOuAjouter(relue, rangDuTerme(relue, lu), nouveau);

  // Bug attrapé : le rang lu à l'ouverture vise un autre terme après une suppression.
  it("remplace le bon terme quand la liste a bougé ou que l'agent l'a complété", () => {
    const complete = terme("Beta", "complété par l'agent");
    expect(enregistrer([complete, gamma, alpha], beta, terme("Bêta"))).toEqual([
      terme("Bêta"),
      gamma,
      alpha,
    ]);
  });

  it("ajoute un terme disparu pendant la saisie", () => {
    expect(enregistrer([alpha, gamma], beta, terme("Beta", "corrigé"))).toEqual([
      alpha,
      gamma,
      terme("Beta", "corrigé"),
    ]);
  });

  // Bug attrapé : renommer le second de deux homonymes efface la définition du premier.
  it("entre deux homonymes d'un ancien glossaire, vise celui qui a été ouvert", () => {
    const [un, deux] = [terme("Marge", "brute"), terme("Marge", "nette")];
    expect(enregistrer([un, deux], deux, terme("Marge nette"))).toEqual([un, terme("Marge nette")]);
  });
});
