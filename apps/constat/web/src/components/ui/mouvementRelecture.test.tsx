import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ANIMATION_BOITE, ANIMATION_VOILE } from "./dialog";
import { Switch } from "./switch";

// Relecture des specs 66 et 67 : classes rendues, jsdom ne calcule pas Tailwind.

describe("modale en sortie", () => {
  // Bug attrapé : pendant ses 150 ms de sortie, la boîte capte encore les clics ; un clic rapide
  // tombe sur un bouton de la modale qui se ferme au lieu de la page.
  it("ne capte plus les clics, boîte et voile", () => {
    expect(ANIMATION_BOITE.split(" ")).toContain("data-closed:pointer-events-none");
    expect(ANIMATION_VOILE.split(" ")).toContain("data-closed:pointer-events-none");
  });
});

describe("pouce de l'interrupteur", () => {
  // Bug attrapé : le pouce garde la courbe par défaut de Tailwind au lieu d'un jeton de la
  // spec 66 ; il se déplace à l'écran, donc `ease-in-out`, sur une durée de l'échelle.
  it("se déplace avec la courbe `ease-in-out` et une durée de jeton", () => {
    const html = renderToStaticMarkup(<Switch aria-label="Essai" />);
    const pouce = html.match(/<span[^>]*data-slot="switch-thumb"[^>]*>/)?.[0] ?? "";
    const classes = (pouce.match(/class="([^"]*)"/)?.[1] ?? "").split(/\s+/);

    expect(classes).toContain("ease-in-out");
    expect(classes).toContain("duration-200");
  });
});
