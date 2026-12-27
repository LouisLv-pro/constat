// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { CarteValidation, type Validation } from "./Validation";

// Spec 67, « Carte de validation » : elle entre en fondu et montée de 8 px, mais le focus arrive
// tout de suite. L'assertion suit le rendu sans attente (ni `waitFor` ni `findBy`) : un focus
// donné à la fin de l'animation, ou après un délai, la fait échouer.
// (CarteValidation.test.tsx couvre déjà le rendu statique : pas de focus sur un bouton.)

afterEach(cleanup);

const memoire: Validation = {
  demandes: [{ nom: "memoriser", args: { note: "Chiffres en k€" } }],
  permises: ["approve", "reject"],
};

describe("CarteValidation, focus", () => {
  // Bug attrapé : le focus est donné à `animationend` (jamais émis en mouvement réduit) ou par un
  // minuteur calé sur les 200 ms de l'entrée ; au clavier, on reste dans la saisie.
  it("donne le focus à la carte dès son apparition", () => {
    render(
      <ul>
        <CarteValidation validation={memoire} onDecider={async () => {}} />
      </ul>,
    );

    const actif = document.activeElement as HTMLElement;
    expect(actif).not.toBe(document.body);
    expect(actif.tagName).not.toBe("BUTTON");
    expect(actif.contains(screen.getByRole("button", { name: "Enregistrer" }))).toBe(true);
  });
});
