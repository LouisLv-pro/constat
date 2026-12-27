import { describe, expect, it } from "vitest";
import { decisionAction, ouvertureSupport, type ConditionsAction } from "./actionDemandee";

const pret: ConditionsAction = {
  lecturePrete: true,
  textesCharges: true,
  textesDisponibles: true,
  enEdition: false,
  onglet: "diaporama",
  enComparaison: false,
  aAvertissements: true,
};

describe("ouvertureSupport", () => {
  const a = { support: "s", version: 2 };
  it("ne rouvre pas (donc ne confirme pas) le support déjà affiché", () => {
    expect(ouvertureSupport(a, { ...a })).toBe("deja");
    expect(ouvertureSupport(a, null)).toBe("deja");
  });
  it("ouvre un autre support ou une autre version", () => {
    expect(ouvertureSupport(a, { support: "t", version: 2 })).toBe("ouvrir");
    expect(ouvertureSupport(a, { support: "s", version: 1 })).toBe("ouvrir");
    expect(ouvertureSupport(null, a)).toBe("ouvrir");
  });
  it("n'a rien à faire sans support ouvert ni visé", () => {
    expect(ouvertureSupport(null, null)).toBe("rien");
  });
});

describe("decisionAction", () => {
  it("attend le chargement du support avant de modifier les textes", () => {
    expect(decisionAction("modifier_textes", { ...pret, lecturePrete: false })).toBe("attendre");
    expect(decisionAction("modifier_textes", { ...pret, textesCharges: false })).toBe("attendre");
    expect(decisionAction("modifier_textes", pret)).toBe("executer");
  });

  it("ne rouvre pas une édition déjà ouverte et ignore une version sans textes", () => {
    expect(decisionAction("modifier_textes", { ...pret, enEdition: true })).toBe("ignorer");
    expect(decisionAction("modifier_textes", { ...pret, textesDisponibles: false })).toBe(
      "ignorer",
    );
    expect(decisionAction("automatiser", { ...pret, textesDisponibles: false })).toBe("ignorer");
  });

  it("ouvre les preuves sauf si l'onglet est déjà affiché", () => {
    expect(decisionAction("voir_preuves", { ...pret, lecturePrete: false })).toBe("executer");
    expect(decisionAction("voir_preuves", { ...pret, onglet: "preuves" })).toBe("ignorer");
    expect(
      decisionAction("voir_preuves", { ...pret, onglet: "preuves", enComparaison: true }),
    ).toBe("executer");
  });

  it("ne montre les avertissements que s'il y en a", () => {
    expect(decisionAction("voir_a_verifier", pret)).toBe("executer");
    expect(decisionAction("voir_a_verifier", { ...pret, aAvertissements: false })).toBe("ignorer");
  });

  it("le plein écran exige le diaporama lu, de n'importe quel onglet (spec 107)", () => {
    expect(decisionAction("plein_ecran", { ...pret, lecturePrete: false })).toBe("attendre");
    expect(decisionAction("plein_ecran", { ...pret, onglet: "preuves" })).toBe("executer");
    expect(decisionAction("plein_ecran", pret)).toBe("executer");
    expect(decisionAction("plein_ecran", { ...pret, enComparaison: true })).toBe("ignorer");
  });
});
