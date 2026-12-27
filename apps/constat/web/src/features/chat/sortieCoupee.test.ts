import { describe, expect, it } from "vitest";
import * as erreurs from "./erreurs";
import * as rubriques from "@/features/parametres/rubriques";

// Spec 81, « Message de coupure » : la classe `sortie_coupee` nomme le réglage à relever et
// propose d'ouvrir Paramètres, Général (mécanisme `LIENS_DIRECTS` existant).
//
// Formes fixées par ces tests (la spec ne les nomme pas) :
// - `LIENS_DIRECTS.sortieCoupee` vaut `"general"` (id de la rubrique Général) ;
// - `affichageErreur(erreur)` rend en plus `lienParametres` : l'id de la rubrique que le lien
//   ouvre (`LIENS_DIRECTS.sortieCoupee` pour `sortie_coupee`) ; `lienCles` reste faux pour elle.
// Les champs nouveaux sont lus par `Record<string, unknown>` : tant qu'ils manquent, chaque test
// échoue, pas la compilation. Le câblage du bouton dans `Chat.tsx` n'est pas couvert (pas de rendu).

const PHRASE =
  "La réponse a été coupée par la limite de sortie. Relève « Tokens de sortie par appel » dans " +
  "Paramètres, Général, ou demande-la en plusieurs fois.";

const COUPEE: erreurs.ErreurEtat = {
  classe: "sortie_coupee",
  message: "Réponse coupée par la limite de tokens de sortie.",
  reessayable: false,
  remise_a: null,
};

function liensDirects(): Record<string, unknown> {
  return rubriques.LIENS_DIRECTS as unknown as Record<string, unknown>;
}

describe("message de coupure (spec 81)", () => {
  it("nomme le réglage « Tokens de sortie par appel » et la rubrique Général", () => {
    // Bug attrapé : l'ancienne phrase reste (« demande-la en plusieurs fois » seul) : l'utilisateur
    // ne sait pas que le plafond se règle.
    expect(erreurs.affichageErreur(COUPEE).phrase).toBe(PHRASE);
  });

  it("garde le détail de l'agent et ne propose ni « Réessayer » ni le lien des clés", () => {
    // Bug attrapé : le lien des clés réutilisé pour la coupure (il ouvrirait Fournisseurs).
    const affichage = erreurs.affichageErreur(COUPEE);

    expect(affichage.detail).toBe(COUPEE.message);
    expect(affichage.reessayer).toBe(false);
    expect(affichage.lienCles).toBe(false);
  });

  it("LIENS_DIRECTS porte un lien sortieCoupee vers la rubrique Général", () => {
    // Bug attrapé : un id de rubrique faux (« reglages ») : la fenêtre s'ouvre sur la première
    // rubrique, sans erreur visible.
    expect(liensDirects().sortieCoupee).toBe("general");
  });

  it("l'affichage de la coupure demande d'ouvrir la rubrique Général", () => {
    // Bug attrapé : la phrase cite Général mais aucun lien n'est proposé sous le message.
    const affichage = erreurs.affichageErreur(COUPEE) as unknown as Record<string, unknown>;

    expect(affichage.lienParametres).toBe("general");
  });

  it("aucune autre classe ne propose le lien vers Général", () => {
    // Bug attrapé : le lien posé pour toute erreur (une panne réseau renverrait aux plafonds).
    for (const classe of erreurs.CLASSES_ERREUR.filter((c) => c !== "sortie_coupee")) {
      const affichage = erreurs.affichageErreur({ ...COUPEE, classe }) as unknown as Record<
        string,
        unknown
      >;
      expect(affichage.lienParametres, classe).not.toBe("general");
    }
  });
});
