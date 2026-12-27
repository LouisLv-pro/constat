import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Spec 87 : DESIGN.md reçoit une échelle de diapositive, générée en jetons de typographie par
// `pnpm tokens` dans `apps/_shared/theme.css` (fichier généré : ce test le lit seulement).
// `pnpm lint:design` est lancé par `pnpm check`, hors vitest.

const THEME = readFileSync(new URL("../../../../../_shared/theme.css", import.meta.url), "utf8");

function jeton(nom: string): Record<string, string> {
  const proprietes: Record<string, string> = {};
  for (const m of THEME.matchAll(new RegExp(`--text-${nom}(--[a-z-]+)?:\\s*([^;]+);`, "g"))) {
    proprietes[m[1] ?? "taille"] = (m[2] ?? "").trim();
  }
  return proprietes;
}

describe("échelle de diapositive dans theme.css (spec 87)", () => {
  // Bug attrapé : DESIGN.md complété sans `pnpm tokens` (classes `text-slide-*` sans effet),
  // ou une taille recopiée de travers.
  it.each([
    ["slide-title", "40px", "600"],
    ["slide-subtitle", "20px", "400"],
    ["slide-body", "20px", "400"],
    ["slide-value", "18px", "500"],
    ["slide-axis", "16px", "400"],
    ["slide-footer", "14px", "400"],
  ])("porte le jeton %s (%s, graisse %s)", (nom, taille, graisse) => {
    const proprietes = jeton(nom);

    expect(proprietes.taille).toBe(taille);
    expect(proprietes["--font-weight"]).toBe(graisse);
  });

  it("donne au titre de diapositive l'interlettrage de la spec (-1,6 px)", () => {
    expect(jeton("slide-title")["--letter-spacing"]).toBe("-1.6px");
  });
});
