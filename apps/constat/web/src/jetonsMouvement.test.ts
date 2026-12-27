import { execFileSync } from "node:child_process";
import { copyFileSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

// Spec 66 : les courbes et les durées de mouvement sont définies dans DESIGN.md et générées dans
// `apps/_shared/theme.css` par `pnpm tokens`.
//
// Le générateur (`scripts/build-tokens.js`, la partie de `pnpm tokens` qui écrit `theme.css`) est
// lancé dans un dossier temporaire avec une copie de DESIGN.md : le test ne réécrit pas le dépôt.
// Il lit `DESIGN.md` et écrit `apps/_shared/theme.css` relativement au dossier courant.
//
// Noms supposés : la spec nomme les courbes (`ease-out`, `ease-in-out`, `ease-drawer`), donc
// `--ease-*` dans `@theme` (utilitaires Tailwind du même nom). Elle ne nomme pas les durées :
// le test vérifie seulement qu'une variable CSS porte chaque valeur, quel que soit son nom.

const DEPOT = fileURLToPath(new URL("../../../../", import.meta.url));
let dossier = "";
let theme = "";

beforeAll(() => {
  dossier = mkdtempSync(join(tmpdir(), "jetons-"));
  copyFileSync(join(DEPOT, "DESIGN.md"), join(dossier, "DESIGN.md"));
  execFileSync("node", [join(DEPOT, "scripts/build-tokens.js")], { cwd: dossier, stdio: "pipe" });
  theme = readFileSync(join(dossier, "apps/_shared/theme.css"), "utf8");
});

afterAll(() => {
  if (dossier) rmSync(dossier, { recursive: true, force: true });
});

/** Valeur de la variable `--nom` dans le bloc `@theme`, espaces normalisés. */
function variableTheme(nom: string, css: string = theme): string | undefined {
  const bloc = css.match(/@theme\s*\{([\s\S]*?)\n\}/)?.[1] ?? "";
  const valeur = bloc.match(new RegExp(`--${nom}:\\s*([^;]+);`))?.[1];
  return valeur?.replace(/\s+/g, " ").trim();
}

/** Toutes les valeurs de durée portées par une variable CSS, en millisecondes. */
function durees(css: string = theme): number[] {
  return [...css.matchAll(/--[\w-]+:\s*(\d+(?:\.\d+)?)(ms|s)\s*;/g)].map(([, n, unite]) =>
    unite === "s" ? Number(n) * 1000 : Number(n),
  );
}

describe("jetons de mouvement générés par pnpm tokens", () => {
  // Bug attrapé : la courbe est écrite dans DESIGN.md mais le générateur l'ignore, et
  // l'utilitaire `ease-out` garde la courbe molle de Tailwind.
  it("définit `ease-out` comme la courbe d'entrée et de sortie", () => {
    expect(variableTheme("ease-out")).toBe("cubic-bezier(0.23, 1, 0.32, 1)");
  });

  // Bug attrapé : les courbes sont recopiées à la main et l'une d'elles est inversée ou oubliée.
  it("définit `ease-in-out` comme la courbe d'un déplacement à l'écran", () => {
    expect(variableTheme("ease-in-out")).toBe("cubic-bezier(0.77, 0, 0.175, 1)");
  });

  // Bug attrapé : les panneaux superposés (spec 67) n'ont pas de courbe propre.
  it("définit `ease-drawer` comme la courbe des panneaux", () => {
    expect(variableTheme("ease-drawer")).toBe("cubic-bezier(0.32, 0.72, 0, 1)");
  });

  // Bug attrapé : une durée de la spec manque au thème, chaque composant code la sienne en dur.
  it("expose les durées d'appui, de survol, de modale, de panneau et de toast", () => {
    expect(durees()).toEqual(expect.arrayContaining([160, 150, 200, 300, 400]));
  });

  // Bug attrapé : DESIGN.md et le générateur sont à jour, mais `pnpm tokens` n'a pas été relancé ;
  // le `theme.css` versionné, celui que l'app importe, n'a pas les jetons.
  it("retrouve les mêmes courbes et durées dans le theme.css versionné", () => {
    const versionne = readFileSync(join(DEPOT, "apps/_shared/theme.css"), "utf8");

    for (const courbe of ["ease-out", "ease-in-out", "ease-drawer"]) {
      expect(variableTheme(courbe, versionne), courbe).toBe(variableTheme(courbe));
    }
    expect(durees(versionne)).toEqual(expect.arrayContaining([160, 150, 200, 300, 400]));
  });

  // Bug attrapé : la section Motion ajoutée à DESIGN.md casse le format lu par `design.md lint`.
  it("laisse `pnpm lint:design` sans erreur", () => {
    const sortie = execFileSync(join(DEPOT, "node_modules/.bin/design.md"), ["lint", "DESIGN.md"], {
      cwd: DEPOT,
      encoding: "utf8",
    });

    expect(sortie).toMatch(/"errors":\s*0\b/);
  });
});
