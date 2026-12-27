import { defineConfig } from "@playwright/test";

// Un dossier de traces par lancement : deux `pnpm e2e` à la fois effaceraient celles de l'autre. Les
// processus d'un même lancement héritent de la variable.
process.env.CONSTAT_E2E_SORTIE ??= String(process.pid);

// `pnpm e2e` (spec 103). Chaque processus a son bac à sable : les essais d'un même processus se
// suivent, ceux de deux processus ne se voient pas.
export default defineConfig({
  testDir: ".",
  testMatch: "**/*.e2e.ts",
  outputDir: `.resultats/${process.env.CONSTAT_E2E_SORTIE}`,
  fullyParallel: true,
  // Un bac pèse environ 700 Mo (agent, navigateur) : trois au plus, l'agent n'a qu'une file.
  workers: 3,
  forbidOnly: !!process.env.CI,
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: [["list"]],
  use: {
    locale: "fr-FR",
    timezoneId: "Europe/Paris",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    launchOptions: {
      // Aucune sortie du poste, et jamais l'instance de travail (`localhost:2024`). Les sous-noms de
      // `localhost` servent aux flux, sur le port du bac (`src/lib/flux.ts`).
      args: ["--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE *.localhost"],
    },
  },
});
