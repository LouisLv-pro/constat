// Thème d'un support (spec 55, décision 0016) : le support suit sa marque, pas le thème de l'app.
// `variablesDeMarque` rend les variables CSS posées sur le conteneur du support, et là seulement
// (exception écrite à la rule front). Les composants gardent les classes de DESIGN.md
// (`bg-canvas`, `text-ink`, `font-heading`…) : ce sont les jetons eux-mêmes qui sont surchargés.
// Les `--color-*` du thème sont résolus sur `:root` (`@theme` non `inline`) : poser `--primary`
// ne suffirait pas, il faut poser `--color-primary`.

import { policeDisponible } from "./polices";
import type { Marque } from "./types";

/** Jetons par défaut d'un support sans marque, copiés de DESIGN.md (un test vérifie la copie). */
export interface Jetons {
  canvas: string;
  surface: string;
  ink: string;
  body: string;
  mute: string;
  hairline: string;
  primary: string;
  onPrimary: string;
  link: string;
  /** Couleurs de couverture de DESIGN.md (la couverture de la spec 88 prend le fond du support). */
  couverture: string;
  surCouverture: string;
  series: readonly [string, string, string, string, string];
  serieAttenuee: string;
  favorable: string;
  defavorable: string;
  neutre: string;
}

export const JETONS: { clair: Jetons; sombre: Jetons } = {
  clair: {
    canvas: "#ffffff",
    surface: "#f5f5f5",
    ink: "#171717",
    body: "#4d4d4d",
    mute: "#888888",
    hairline: "#ebebeb",
    primary: "#171717",
    onPrimary: "#ffffff",
    link: "#0070f3",
    couverture: "#171717",
    surCouverture: "#ffffff",
    series: ["#2f74d0", "#d0561b", "#00876a", "#a87600", "#c7457c"],
    serieAttenuee: "#d4d4d4",
    favorable: "#0070f3",
    defavorable: "#e5484d",
    neutre: "#8f8f8f",
  },
  sombre: {
    canvas: "#0a0a0a",
    surface: "#1a1a1a",
    ink: "#ededed",
    body: "#a1a1a1",
    mute: "#8f8f8f",
    hairline: "#2e2e2e",
    primary: "#ededed",
    onPrimary: "#0a0a0a",
    link: "#52a8ff",
    couverture: "#000000",
    surCouverture: "#ededed",
    series: ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b"],
    serieAttenuee: "#3d3d3d",
    favorable: "#52a8ff",
    defavorable: "#ff6166",
    neutre: "#6f6f6f",
  },
};

/** Pile de DESIGN.md (`scripts/build-tokens.js`) ; une police du jeu de la marque passe devant. */
export const PILE_SANS = '"Geist Variable", Geist, Inter, system-ui, -apple-system, sans-serif';

/** Fond de la pastille du logo de couverture : le logo déposé est la variante pour fond clair. */
const PASTILLE = "#ffffff";

const RE_COULEUR = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i;
const RE_POLICE = /^[\p{L}\p{Nd} _.-]{1,60}$/u;

/** `#rrggbb` en minuscules, ou `null` pour tout ce qui n'est pas `#RGB` ou `#RRGGBB`. */
export function couleurValide(valeur: unknown): string | null {
  if (typeof valeur !== "string") return null;
  const brute = valeur.trim();
  if (!RE_COULEUR.test(brute)) return null;
  const chiffres = brute.slice(1).toLowerCase();
  return `#${chiffres.length === 3 ? [...chiffres].map((c) => c + c).join("") : chiffres}`;
}

function canaux(hex: string): [number, number, number] {
  const n = Number.parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

/** Luminance relative WCAG d'une couleur `#rrggbb`. */
export function luminance(hex: string): number {
  const [r, g, b] = canaux(hex).map((c) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Rapport de contraste WCAG entre deux couleurs `#rrggbb`. */
export function contraste(a: string, b: string): number {
  const [claire, foncee] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (claire + 0.05) / (foncee + 0.05);
}

/** Mélange `part` de `a` dans `b`, en sRGB. */
export function melanger(a: string, b: string, part: number): string {
  const ca = canaux(a);
  const cb = canaux(b);
  return `#${ca
    .map((c, i) => Math.round(c * part + (cb[i] ?? 0) * (1 - part)))
    .map((c) => c.toString(16).padStart(2, "0"))
    .join("")}`;
}

/** Nom de police cité, ou `null` s'il porte un caractère hors lettres, chiffres, espace, `_.-`. */
export function policeCitee(nom: unknown): string | null {
  if (typeof nom !== "string") return null;
  const propre = nom.trim();
  return RE_POLICE.test(propre) ? `"${propre}"` : null;
}

/**
 * Police citée d'un rôle (titres ou texte), ou `null` pour la pile de DESIGN.md (Geist). Un nom
 * du jeu passe ; un nom valide hors du jeu donne Geist ; un nom absent ou invalide prend la
 * police du jeu de l'autre rôle.
 */
function policeDuRole(nom: unknown, autre: unknown): string | null {
  const duJeu = policeDisponible(nom);
  if (duJeu !== null) return policeCitee(duJeu);
  if (policeCitee(nom) !== null) return null;
  return policeCitee(policeDisponible(autre));
}

const RE_LOGO = /^data:image\/(png|svg\+xml)[;,]/;

/** Le logo de la version, seulement s'il est une adresse `data:` d'image PNG ou SVG. */
export function logoAffichable(logo: unknown): string | null {
  return typeof logo === "string" && RE_LOGO.test(logo) ? logo : null;
}

/** Le support est-il sombre ? Sans marque : clair. */
export function estSombre(marque: Marque | null): boolean {
  return marque?.sombre === true;
}

/** Jetons par défaut du mode de la marque. */
export function jetonsDe(marque: Marque | null): Jetons {
  return estSombre(marque) ? JETONS.sombre : JETONS.clair;
}

/**
 * Variables CSS du conteneur d'un support. Couleurs de marque validées (`#RGB` ou `#RRGGBB`,
 * sinon le jeton par défaut), polices du jeu embarqué (spec 88 : une autre police donne Geist ;
 * un rôle sans nom valide prend la police du jeu de l'autre), cinq couleurs de série (celles de la marque, puis
 * la palette par défaut). Les couleurs de sens et la série atténuée ne viennent jamais de la
 * marque.
 */
export function variablesDeMarque(marque: Marque | null): Record<string, string> {
  const jetons = jetonsDe(marque);
  const couleurs = marque?.couleurs ?? {};
  const fondMarque = couleurValide(couleurs.background);
  const texteMarque = couleurValide(couleurs.text);
  const primaireMarque = couleurValide(couleurs.primary);

  const fond = fondMarque ?? jetons.canvas;
  const texte = texteMarque ?? jetons.ink;
  const derive = fondMarque !== null || texteMarque !== null;
  const body = derive ? melanger(texte, fond, 0.74) : jetons.body;
  const mute = derive ? melanger(texte, fond, 0.6) : jetons.mute;
  const hairline = derive ? melanger(texte, fond, 0.12) : jetons.hairline;
  const surface = derive ? melanger(texte, fond, 0.045) : jetons.surface;
  const primaire = primaireMarque ?? jetons.primary;
  const surPrimaire =
    primaireMarque === null
      ? jetons.onPrimary
      : contraste(fond, primaire) >= contraste(texte, primaire)
        ? fond
        : texte;

  const series = (marque?.series ?? [])
    .map(couleurValide)
    .filter((c): c is string => c !== null)
    .slice(0, 5);
  const palette = jetons.series.map((defaut, i) => series[i] ?? defaut);

  const titres = policeDuRole(marque?.polices.heading, marque?.polices.body);
  const corps = policeDuRole(marque?.polices.body, marque?.polices.heading);

  const variables: Record<string, string> = {
    "--color-canvas": fond,
    "--color-canvas-soft-2": surface,
    "--color-ink": texte,
    "--color-body": body,
    "--color-mute": mute,
    "--color-hairline": hairline,
    "--color-primary": primaire,
    "--color-on-primary": surPrimaire,
    // Spec 87 : une seule couleur d'accent dans le support, `link` prend celle de la série 1.
    "--color-link": palette[0] ?? jetons.link,
    // Spec 88 : pastille blanche sous un logo trop peu contrasté sur le fond (décidé par Python).
    "--couverture-pastille": PASTILLE,
    // Rôles shadcn lus par l'infobulle de `chart.tsx`.
    "--color-background": fond,
    "--color-foreground": texte,
    "--color-muted-foreground": body,
    "--color-muted": surface,
    "--color-border": hairline,
    "--color-series-muted": jetons.serieAttenuee,
    "--color-trend-favorable": jetons.favorable,
    "--color-trend-unfavorable": jetons.defavorable,
    "--color-trend-neutral": jetons.neutre,
    "--font-sans": corps ? `${corps}, ${PILE_SANS}` : PILE_SANS,
    "--font-heading": titres ? `${titres}, ${PILE_SANS}` : PILE_SANS,
  };
  palette.forEach((couleur, i) => {
    variables[`--chart-${i + 1}`] = couleur;
    variables[`--color-chart-${i + 1}`] = couleur;
  });
  return variables;
}
