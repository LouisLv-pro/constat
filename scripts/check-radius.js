// Vérifie les rayons des composants shadcn (apps/*/web/src/components/ui) :
// contrôles et champs `rounded-sm`, cartes `rounded-md`, modales `rounded-lg`.
// Un `shadcn add` apporte souvent `rounded-lg` ou plus : ce script le signale. Usage : pnpm lint:radius
import { readdirSync, readFileSync, existsSync } from "node:fs";
import { join } from "node:path";

// Seules les modales ont droit à `rounded-lg`.
const MODALS = new Set(["dialog.tsx", "alert-dialog.tsx", "sheet.tsx", "drawer.tsx"]);
const TOO_ROUND = /\brounded(?:-[trblse]{1,2})?-(?:lg|xl|2xl|3xl|4xl)\b/g;

const problems = [];
for (const app of readdirSync("apps")) {
  const dir = join("apps", app, "web/src/components/ui");
  if (!existsSync(dir)) continue;
  for (const file of readdirSync(dir).filter((f) => f.endsWith(".tsx"))) {
    const lines = readFileSync(join(dir, file), "utf8").split("\n");
    lines.forEach((line, i) => {
      for (const [cls] of line.matchAll(TOO_ROUND)) {
        if (MODALS.has(file) && cls.endsWith("-lg")) continue;
        problems.push(`${join(dir, file)}:${i + 1}  ${cls}`);
      }
    });
  }
}

if (problems.length > 0) {
  console.error("Rayons hors DESIGN.md (contrôles rounded-sm, cartes rounded-md) :");
  for (const p of problems) console.error(`  ${p}`);
  process.exit(1);
}
