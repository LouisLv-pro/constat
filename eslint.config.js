import js from "@eslint/js";
import tseslint from "typescript-eslint";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import prettier from "eslint-config-prettier";

export default tseslint.config(
  {
    ignores: ["**/node_modules/", "**/dist/", "**/.venv/", "**/.langgraph_api/", "**/.resultats/"],
  },
  js.configs.recommended,
  tseslint.configs.recommended,
  {
    files: ["apps/*/web/src/**/*.{ts,tsx}"],
    languageOptions: { globals: { ...globals.browser } },
    extends: [reactHooks.configs.flat.recommended],
    rules: {
      "@typescript-eslint/no-unused-vars": ["warn", { argsIgnorePattern: "^_" }],
      eqeqeq: ["error", "always"],
    },
  },
  {
    files: ["*.js", "scripts/**/*.js", "apps/*/web/*.{js,ts}", "apps/*/web/e2e/**/*.ts"],
    languageOptions: { globals: { ...globals.node } },
  },
  {
    // Une fixture Playwright sans dépendance s'écrit `async ({}, use)`.
    files: ["apps/*/web/e2e/**/*.ts"],
    rules: { "no-empty-pattern": "off" },
  },
  prettier,
);
