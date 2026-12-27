import { describe, expect, it } from "vitest";
import { messagesPourConfirmation, modeleDuFil } from "./modeleFil";

describe("modeleDuFil", () => {
  const choix = { modele: "openrouter:essai/a", humains: 2 };

  // Bug attrapé : le choix local n'est pas pris en compte avant l'envoi.
  it("garde le choix local tant que rien n'a été envoyé depuis", () => {
    expect(modeleDuFil(choix, 2, false, null)).toBe("openrouter:essai/a");
  });

  // Bug attrapé : un modèle refusé par le serveur (état remis à null) est renvoyé à chaque tour.
  it("revient à l'état du fil après un envoi, même quand le serveur a remis null", () => {
    expect(modeleDuFil(choix, 3, false, null)).toBeNull();
    expect(modeleDuFil(choix, 3, false, "openrouter:essai/b")).toBe("openrouter:essai/b");
  });

  it("garde le choix pendant le tour qui le porte", () => {
    expect(modeleDuFil(choix, 3, true, null)).toBe("openrouter:essai/a");
  });

  it("sans choix local, l'état du fil fait foi", () => {
    expect(modeleDuFil(null, 0, false, undefined)).toBeNull();
    expect(modeleDuFil(null, 1, false, "openrouter:essai/b")).toBe("openrouter:essai/b");
  });
});

describe("messagesPourConfirmation", () => {
  // Bug attrapé : un choix fait pendant le chargement d'un fil rouvert saute la confirmation.
  it("compte un fil rouvert en chargement comme commencé", () => {
    expect(messagesPourConfirmation(true, true, 0)).toBe(1);
  });

  it("laisse un fil neuf vide et un fil chargé tel quel", () => {
    expect(messagesPourConfirmation(false, false, 0)).toBe(0);
    expect(messagesPourConfirmation(true, false, 4)).toBe(4);
  });
});
