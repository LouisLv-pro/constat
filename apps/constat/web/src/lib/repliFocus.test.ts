// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { focaliserSaisie } from "@/lib/repliFocus";

const imageSuivante = () => new Promise((suite) => requestAnimationFrame(suite));
const element = <T extends HTMLElement>(selecteur: string) =>
  document.querySelector<T>(selecteur) ?? expect.fail(`${selecteur} absent`);

describe("focaliserSaisie", () => {
  beforeEach(() => {
    document.body.innerHTML = `
      <input aria-label="Filtrer" />
      <div data-barre-superposee><button>Ligne</button></div>
      <textarea aria-label="Message">brouillon</textarea>`;
  });
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("donne le focus à la saisie, curseur à la fin", async () => {
    element("input").focus();
    focaliserSaisie();
    await imageSuivante();
    const champ = element<HTMLTextAreaElement>("textarea");
    expect(document.activeElement).toBe(champ);
    expect(champ.selectionStart).toBe("brouillon".length);
  });

  // Bug attrapé : la fin d'une attente (dépôt, décision) prend le focus pendant une frappe ailleurs.
  it("à la fin d'une attente, ne prend le focus que s'il n'est nulle part", async () => {
    element("input").focus();
    focaliserSaisie({ siLibre: true });
    await imageSuivante();
    expect(document.activeElement).toBe(element("input"));

    element("input").blur();
    focaliserSaisie({ siLibre: true });
    await imageSuivante();
    expect(document.activeElement).toBe(element("textarea"));
  });

  // Bug attrapé : dans une fenêtre étroite, le focus passe sous la barre, qu'Échap ne replie plus.
  it("laisse le focus à la barre superposée, qui recouvre la saisie", async () => {
    element("[data-barre-superposee] button").focus();
    focaliserSaisie();
    await imageSuivante();
    expect(document.activeElement).toBe(element("[data-barre-superposee] button"));
  });
});
