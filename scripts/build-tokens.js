// Génère apps/_shared/theme.css (thème Tailwind v4 + variables shadcn) depuis le front matter
// de DESIGN.md. Usage : pnpm tokens (exporte aussi apps/_shared/design-tokens.json).
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { parse } from "yaml";

const SOURCE = "DESIGN.md";
const OUTPUT = "apps/_shared/theme.css";

// Valeurs décrites dans la prose de DESIGN.md (Typography, Elevation, Known Gaps) :
// la spec DESIGN.md n'a pas de groupe de tokens pour elles.
const FONTS = {
  sans: '"Geist Variable", Geist, Inter, system-ui, -apple-system, sans-serif',
  mono: '"Geist Mono Variable", "Geist Mono", ui-monospace, SFMono-Regular, Menlo, monospace',
};
const HAIRLINE_RING = "inset 0 0 0 1px #00000014";
const SHADOWS = {
  "level-1": HAIRLINE_RING,
  "level-2": `0 1px 1px #00000005, 0 2px 2px #0000000a, ${HAIRLINE_RING}`,
  "level-3": `0 2px 2px #0000000a, 0 8px 8px -8px #0000000a, ${HAIRLINE_RING}`,
  "level-4": `0 2px 2px #0000000a, 0 8px 16px -4px #0000000a, ${HAIRLINE_RING}`,
  "level-5": `0 1px 1px #00000005, 0 8px 16px -4px #0000000a, 0 24px 32px -8px #0000000f, ${HAIRLINE_RING}`,
};
// Mode sombre (DESIGN.md, Dark Mode) : mêmes décalages, ombres noires plus marquées et anneau
// hairline en blanc translucide (une ombre noire ne se voit pas sur fond noir).
const DARK_HAIRLINE_RING = "inset 0 0 0 1px #ffffff24";
const DARK_SHADOWS = {
  "level-1": DARK_HAIRLINE_RING,
  "level-2": `0 1px 1px #0000003d, 0 2px 2px #0000003d, ${DARK_HAIRLINE_RING}`,
  "level-3": `0 2px 2px #0000003d, 0 8px 8px -8px #00000066, ${DARK_HAIRLINE_RING}`,
  "level-4": `0 2px 2px #0000003d, 0 8px 16px -4px #00000066, ${DARK_HAIRLINE_RING}`,
  "level-5": `0 1px 1px #0000003d, 0 8px 16px -4px #00000066, 0 24px 32px -8px #00000066, ${DARK_HAIRLINE_RING}`,
};

// Rôles sémantiques de shadcn/ui, résolus vers les couleurs de DESIGN.md.
const SHADCN = {
  background: "canvas-soft",
  foreground: "ink",
  card: "canvas",
  "card-foreground": "ink",
  popover: "canvas",
  "popover-foreground": "ink",
  primary: "primary",
  "primary-foreground": "on-primary",
  secondary: "canvas-soft-2",
  "secondary-foreground": "ink",
  muted: "canvas-soft-2",
  "muted-foreground": "body",
  accent: "canvas-soft-2",
  "accent-foreground": "ink",
  destructive: "error",
  border: "hairline",
  input: "hairline",
  ring: "link",
  "chart-1": "gradient-develop-start",
  "chart-2": "gradient-preview-start",
  "chart-3": "gradient-ship-start",
  "chart-4": "cyan-deep",
  "chart-5": "warning",
  sidebar: "canvas",
  "sidebar-foreground": "ink",
  "sidebar-primary": "primary",
  "sidebar-primary-foreground": "on-primary",
  "sidebar-accent": "canvas-soft-2",
  "sidebar-accent-foreground": "ink",
  "sidebar-border": "hairline",
  "sidebar-ring": "link",
};

/**
 * @param {Record<string, string>} vars
 * @param {string} indent
 */
function declarations(vars, indent) {
  return Object.entries(vars)
    .map(([name, value]) => `${indent}--${name}: ${value};`)
    .join("\n");
}

/** @param {Record<string, any>} tokens */
function buildCss(tokens) {
  const theme = {};

  // `primary` est fourni par le rôle shadcn du même nom (même valeur) : pas de doublon.
  for (const [name, value] of Object.entries(tokens.colors)) {
    if (name !== "primary") theme[`color-${name}`] = value.toLowerCase();
  }
  for (const role of Object.keys(SHADCN)) theme[`color-${role}`] = `var(--${role})`;

  theme["font-sans"] = FONTS.sans;
  theme["font-mono"] = FONTS.mono;
  theme["font-heading"] = "var(--font-sans)";

  // Typographie : `text-display-xl` applique taille, interligne, graisse et approche.
  for (const [name, t] of Object.entries(tokens.typography)) {
    theme[`text-${name}`] = t.fontSize;
    theme[`text-${name}--line-height`] = t.lineHeight;
    theme[`text-${name}--font-weight`] = String(t.fontWeight);
    if (t.letterSpacing) theme[`text-${name}--letter-spacing`] = t.letterSpacing;
  }

  for (const [name, value] of Object.entries(tokens.rounded)) theme[`radius-${name}`] = value;
  for (const [name, value] of Object.entries(SHADOWS)) theme[`shadow-${name}`] = value;

  // Mouvement (groupe `motion`, clé propre comme `colors-dark`) : `--ease-*` sont les utilitaires
  // Tailwind du même nom ; `--duration-*` documentent l'échelle (Tailwind n'a pas cet espace).
  const motion = tokens.motion ?? {};
  for (const [name, value] of Object.entries(motion.easing ?? {})) theme[`ease-${name}`] = value;
  for (const [name, value] of Object.entries(motion.duration ?? {})) {
    theme[`duration-${name}`] = value;
  }

  const roles = Object.fromEntries(
    Object.entries(SHADCN).map(([role, color]) => [role, tokens.colors[color]]),
  );
  roles.radius = tokens.rounded.sm;

  // Bloc sombre : chaque couleur de `colors` doit avoir sa valeur dans `colors-dark`.
  const darkColors = tokens["colors-dark"] ?? {};
  const missing = Object.keys(tokens.colors).filter((name) => !(name in darkColors));
  if (missing.length > 0) {
    throw new Error(`${SOURCE} : colors-dark ne définit pas ${missing.join(", ")}.`);
  }
  const dark = {};
  for (const [name, value] of Object.entries(darkColors)) {
    if (name !== "primary") dark[`color-${name}`] = value.toLowerCase();
  }
  for (const [name, value] of Object.entries(DARK_SHADOWS)) dark[`shadow-${name}`] = value;
  for (const [role, color] of Object.entries(SHADCN)) dark[role] = darkColors[color].toLowerCase();

  const spacing = Object.entries(tokens.spacing)
    .map(([name, value]) => `${name} ${value} = ${parseInt(value, 10) / 4}`)
    .join(", ");

  return `/* Généré par scripts/build-tokens.js depuis DESIGN.md. Ne pas éditer : lancer pnpm tokens. */

@custom-variant dark (&:is(.dark *));

/*
 * Espacements : l'unité Tailwind vaut 4px, comme la base de DESIGN.md, donc chaque token
 * a son équivalent natif (p-4 = spacing.md). Correspondances : ${spacing}.
 */
@theme {
  --spacing: 4px;

${declarations(theme, "  ")}
}

/* Rôles shadcn/ui du thème clair. */
:root {
  color-scheme: light;

${declarations(roles, "  ")}
}

/*
 * Mode sombre (DESIGN.md, colors-dark) : actif quand <html> porte la classe \`dark\`.
 * Redéfinit les couleurs de @theme, les ombres et les rôles shadcn.
 */
.dark {
  color-scheme: dark;

${declarations(dark, "  ")}
}

@layer base {
  * {
    @apply border-border outline-ring/50;
  }

  html {
    @apply font-sans;
  }

  body {
    @apply bg-background text-foreground text-body-md antialiased;
  }

  ::selection {
    background: var(--color-selection-bg);
    color: var(--color-selection-fg);
  }

  code,
  kbd,
  pre {
    @apply font-mono;
  }
}
`;
}

const frontMatter = readFileSync(SOURCE, "utf8").match(/^---\n([\s\S]*?)\n---\n/);
if (!frontMatter) throw new Error(`${SOURCE} : front matter introuvable.`);

mkdirSync("apps/_shared", { recursive: true });
writeFileSync(OUTPUT, buildCss(parse(frontMatter[1])));
console.log(`${OUTPUT} généré.`);
