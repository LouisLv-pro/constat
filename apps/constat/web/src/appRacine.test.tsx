import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import App from "./App";

// Spec 64 : le document ne défile jamais. La racine de l'app occupe la hauteur de la fenêtre
// (`h-dvh`) et coupe ce qui dépasse (`overflow-hidden`) ; chaque zone défile dans son cadre.

function classesRacine(): string[] {
  const html = renderToStaticMarkup(<App />);
  const premiere = /^<[a-z]+[^>]*\sclass="([^"]*)"/.exec(html);
  return premiere?.[1]?.split(/\s+/) ?? [];
}

describe("racine de l'app (spec 64)", () => {
  it("la racine porte h-dvh et overflow-hidden", () => {
    const classes = classesRacine();

    expect(classes).toContain("h-dvh");
    expect(classes).toContain("overflow-hidden");
  });
});
