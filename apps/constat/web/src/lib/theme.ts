// Spec 48 : thème clair / sombre / selon le système, posé par la classe `dark` sur la racine
// (`<html>`) avant le premier rendu. Le support suit sa marque, pas cette classe (spec 55,
// `features/visionneuse/theme.ts`).
import { CLE_ETAT, estTheme, type Stockage, type ThemeInterface } from "./etatInterface";

// Une seule définition du thème et de son garde : celle de `etatInterface`.
export { estTheme };
export type Theme = ThemeInterface;

export const THEMES: readonly Theme[] = ["clair", "sombre", "systeme"] as const;
export const THEME_DEFAUT: Theme = "systeme";

export interface ListeClasses {
  toggle: (classe: string, force?: boolean) => boolean;
}

export interface ElementRacine {
  classList: ListeClasses;
}

/** Vrai si la classe `dark` doit être posée sur la racine pour ce thème et ce système. */
export function estSombre(theme: Theme, systemeSombre: boolean): boolean {
  if (theme === "sombre") return true;
  if (theme === "clair") return false;
  return systemeSombre;
}

/**
 * Pose ou retire la classe `dark` sur la seule racine passée en argument (sans toucher aux autres
 * classes), et rend si le mode sombre est actif.
 */
export function appliquerTheme(
  racine: ElementRacine,
  theme: Theme,
  systemeSombre: boolean,
): boolean {
  const sombre = estSombre(theme, systemeSombre);
  racine.classList.toggle("dark", sombre);
  return sombre;
}

/**
 * Lit le thème depuis `CLE_ETAT` avant le premier rendu (évite un éclair clair en mode sombre)
 * et rend si le mode sombre s'applique. En cas d'absence, de version étrangère ou de JSON cassé,
 * retombe sur le thème par défaut (système).
 */
export function themeInitialDepuisStockage(
  stockage: Pick<Stockage, "getItem">,
  systemeSombre: boolean,
): boolean {
  try {
    const brut = stockage.getItem(CLE_ETAT);
    if (brut === null) return estSombre(THEME_DEFAUT, systemeSombre);
    const valeur: unknown = JSON.parse(brut);
    if (
      typeof valeur !== "object" ||
      valeur === null ||
      Array.isArray(valeur) ||
      (valeur as Record<string, unknown>).version !== 1
    ) {
      return estSombre(THEME_DEFAUT, systemeSombre);
    }
    const brutTheme = (valeur as Record<string, unknown>).theme;
    const theme = estTheme(brutTheme) ? brutTheme : THEME_DEFAUT;
    return estSombre(theme, systemeSombre);
  } catch {
    return estSombre(THEME_DEFAUT, systemeSombre);
  }
}

/** Vrai si le navigateur préfère le mode sombre. */
export function prefererSombreSysteme(): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") return false;
  return window.matchMedia("(prefers-color-scheme: dark)").matches;
}

/**
 * Applique le thème stocké sur `document.documentElement` avant le premier rendu et suit les
 * changements de préférence du système tant que le thème vaut « systeme ».
 */
export function initialiserTheme(): () => void {
  if (typeof document === "undefined" || typeof window === "undefined") return () => undefined;
  const media =
    typeof window.matchMedia === "function"
      ? window.matchMedia("(prefers-color-scheme: dark)")
      : null;
  const appliquerDepuisStockage = (systemeSombre: boolean) => {
    try {
      const sombre = themeInitialDepuisStockage(globalThis.localStorage, systemeSombre);
      document.documentElement.classList.toggle("dark", sombre);
    } catch {
      document.documentElement.classList.toggle("dark", estSombre(THEME_DEFAUT, systemeSombre));
    }
  };

  appliquerDepuisStockage(media?.matches ?? false);

  if (!media) return () => undefined;
  const surChangement = (event: MediaQueryListEvent) => {
    appliquerDepuisStockage(event.matches);
  };
  media.addEventListener("change", surChangement);
  return () => media.removeEventListener("change", surChangement);
}
