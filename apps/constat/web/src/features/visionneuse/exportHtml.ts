// Export d'un support (spec 55) : logique pure. Le composant de montage (`export.tsx`) lit les
// diapositives montées hors champ en un arbre neutre (balise, attributs, styles calculés,
// texte) ; ce module le sérialise en une page autonome : échappement de tout texte, liste
// blanche de balises et d'attributs, une feuille de styles en ligne aux classes dédupliquées,
// aucun script, et la politique de sécurité de la spec.

import { POLICES, type PoliceEmbarquee } from "./polices";

export const POLITIQUE =
  "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'";

export type Noeud = { texte: string } | Element;

export interface Element {
  balise: string;
  attributs: [string, string][];
  /** Déclarations CSS calculées, déjà résolues (`propriete:valeur`), dans un ordre stable. */
  styles: [string, string][];
  enfants: Noeud[];
}

/** Balises écrites dans la page ; une autre balise est écartée avec tout son contenu. */
export const BALISES_PERMISES = new Set([
  "div",
  "span",
  "p",
  "h1",
  "h2",
  "h3",
  "ul",
  "ol",
  "li",
  "header",
  "footer",
  "aside",
  "section",
  "table",
  "thead",
  "tbody",
  "tr",
  "th",
  "td",
  "img",
  "svg",
  "g",
  "path",
  "rect",
  "circle",
  "line",
  "polyline",
  "polygon",
  "text",
  "tspan",
  "title",
  "defs",
  "clipPath",
]);

const BALISES_VIDES = new Set(["img"]);

/** Attributs écrits ; `on…`, `style`, `href`, `xmlns` et les autres sont écartés. */
const ATTRIBUTS_PERMIS = new Set([
  "alt",
  "title",
  "scope",
  "colspan",
  "rowspan",
  "aria-hidden",
  "role",
  "id",
  "x",
  "y",
  "x1",
  "y1",
  "x2",
  "y2",
  "cx",
  "cy",
  "r",
  "rx",
  "ry",
  "dx",
  "dy",
  "width",
  "height",
  "d",
  "points",
  "transform",
  "viewBox",
  "fill",
  "stroke",
  "stroke-width",
  "stroke-dasharray",
  "stroke-linecap",
  "stroke-linejoin",
  "fill-opacity",
  "stroke-opacity",
  "opacity",
  "text-anchor",
  "dominant-baseline",
  "font-size",
  "font-weight",
  "clip-path",
  "preserveAspectRatio",
]);

const RE_IMAGE_DONNEES = /^data:image\/(png|svg\+xml)[;,]/;
const RE_REFERENCE_LOCALE = /^url\(#[\w:.-]+\)$/;

/** Échappe un texte pour le corps d'un élément HTML. */
export function echapperTexte(texte: string): string {
  return texte.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/** Échappe une valeur d'attribut entre guillemets doubles. */
export function echapperAttribut(valeur: string): string {
  return echapperTexte(valeur).replace(/"/g, "&quot;");
}

/**
 * Rend une valeur CSS sûre dans une balise `<style>` : `<` devient l'échappement CSS `\3c `
 * (aucun `</style>` possible) ; une valeur qui charge une ressource (`url(`, `@import`) ou
 * qui sortirait de sa déclaration (`;`, accolade, antislash) est refusée (`null`).
 */
export function valeurCssSure(valeur: string): string | null {
  if (/url\s*\(|@import|expression\s*\(|[;{}\\]/i.test(valeur)) return null;
  return valeur.replace(/</g, "\\3c ");
}

function attributSur(balise: string, nom: string, valeur: string): boolean {
  if (nom === "src") return balise === "img" && RE_IMAGE_DONNEES.test(valeur);
  if (!ATTRIBUTS_PERMIS.has(nom)) return false;
  if (/url\s*\(/i.test(valeur))
    return (
      (nom === "clip-path" || nom === "fill" || nom === "stroke") &&
      RE_REFERENCE_LOCALE.test(valeur)
    );
  return !/^\s*javascript:/i.test(valeur);
}

/** Déclarations d'un élément, en une chaîne stable (clé de déduplication des classes). */
function declarations(styles: [string, string][]): string {
  const sures: string[] = [];
  for (const [propriete, valeur] of styles) {
    if (!/^-?[a-z][a-z-]*$/.test(propriete)) continue;
    const sure = valeurCssSure(valeur);
    if (sure !== null) sures.push(`${propriete}:${sure}`);
  }
  return sures.join(";");
}

interface Feuille {
  classes: Map<string, string>;
}

function classeDe(feuille: Feuille, styles: [string, string][]): string | null {
  const bloc = declarations(styles);
  if (bloc === "") return null;
  let classe = feuille.classes.get(bloc);
  if (!classe) {
    classe = `e${feuille.classes.size.toString(36)}`;
    feuille.classes.set(bloc, classe);
  }
  return classe;
}

function serialiserNoeud(noeud: Noeud, feuille: Feuille, morceaux: string[]): void {
  if ("texte" in noeud) {
    morceaux.push(echapperTexte(noeud.texte));
    return;
  }
  if (!BALISES_PERMISES.has(noeud.balise)) return;
  const attributs: string[] = [];
  const classe = classeDe(feuille, noeud.styles);
  if (classe) attributs.push(`class="${classe}"`);
  for (const [nom, valeur] of noeud.attributs) {
    if (attributSur(noeud.balise, nom, valeur))
      attributs.push(`${nom}="${echapperAttribut(valeur)}"`);
  }
  morceaux.push(`<${noeud.balise}${attributs.length > 0 ? ` ${attributs.join(" ")}` : ""}>`);
  if (BALISES_VIDES.has(noeud.balise)) return;
  for (const enfant of noeud.enfants) serialiserNoeud(enfant, feuille, morceaux);
  morceaux.push(`</${noeud.balise}>`);
}

/** Corps HTML des diapositives et règles de la feuille qui va avec. */
export function serialiser(diapositives: Noeud[]): { corps: string; regles: string } {
  const feuille: Feuille = { classes: new Map() };
  const morceaux: string[] = [];
  for (const diapositive of diapositives) {
    morceaux.push('<section class="page">');
    serialiserNoeud(diapositive, feuille, morceaux);
    morceaux.push("</section>");
  }
  const regles = [...feuille.classes].map(([bloc, classe]) => `.${classe}{${bloc}}`).join("\n");
  return { corps: morceaux.join(""), regles };
}

export interface OptionsPage {
  titre: string;
  diapositives: Noeud[];
  /** Fond de la page autour des diapositives (couleur déjà validée). */
  fond: string;
  largeur: number;
  hauteur: number;
  /**
   * Spec 93 : pages A4 portrait, dessinées à `largeur` × `hauteur` et réduites de ce facteur à
   * l'impression. Absent : une diapositive par page, au format de la diapositive.
   */
  reductionA4?: number;
  /** Spec 88 : fichiers des polices de la marque, écrits en `data:` (`font-src data:`). */
  polices?: PoliceEmbarquee[];
}

const FAMILLES_EMBARQUEES = new Set<string>(POLICES);
const RE_BASE64 = /^(?:[A-Za-z0-9+/]{4})*(?:[A-Za-z0-9+/]{2}==|[A-Za-z0-9+/]{3}=)?$/;

/**
 * Une règle `@font-face` en `data:` par police embarquée. Vérification propre (`valeurCssSure`
 * refuse `url(`) : famille du jeu, graisse 400 ou 600, base64 strict ; sinon la police est écartée.
 */
export function reglesPolices(polices: readonly PoliceEmbarquee[]): string {
  return polices
    .filter(
      ({ famille, poids, donnees }) =>
        typeof famille === "string" &&
        FAMILLES_EMBARQUEES.has(famille) &&
        (poids === 400 || poids === 600) &&
        typeof donnees === "string" &&
        donnees.length > 0 &&
        RE_BASE64.test(donnees),
    )
    .map(
      ({ famille, poids, donnees }) =>
        `@font-face{font-family:"${famille}";font-style:normal;font-weight:${poids};src:url(data:font/woff2;base64,${donnees}) format("woff2")}`,
    )
    .join("\n");
}

/**
 * Page autonome : politique en tête, feuille en ligne (variables déjà résolues dans les styles
 * calculés), une diapositive par page à l'impression, en paysage, couleurs conservées.
 */
export function assemblerPage(options: OptionsPage): string {
  const { corps, regles } = serialiser(options.diapositives);
  const polices = reglesPolices(options.polices ?? []);
  const fond = valeurCssSure(options.fond) ?? "#f5f5f5";
  const a4 = options.reductionA4;
  // Un dixième de millimètre de moins que la feuille : un arrondi n'ajoute pas de page blanche.
  const impression =
    a4 === undefined
      ? `@page{size:${options.largeur}px ${options.hauteur}px;margin:0}`
      : `@page{size:A4 portrait;margin:0}
@media print{.page{width:210mm;height:296.9mm}.page>*{transform:scale(${a4});transform-origin:0 0}}`;
  const base = `html,body{margin:0;padding:0}
body{background:${fond};font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
*{-webkit-print-color-adjust:exact;print-color-adjust:exact}
main{display:flex;flex-direction:column;align-items:center;gap:32px;padding:32px 0}
.page{display:block;position:relative;flex:none;width:${options.largeur}px;height:${options.hauteur}px;overflow:hidden;box-shadow:0 2px 8px #0000001f}
${impression}
@media print{body{background:none}main{display:block;padding:0}.page{box-shadow:none;break-after:page;page-break-after:always}.page:last-child{break-after:auto;page-break-after:auto}}`;
  return `<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="${echapperAttribut(POLITIQUE)}">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>${echapperTexte(options.titre)}</title>
<style>
${polices}
${base}
${regles}
</style>
</head>
<body>
<main>${corps}</main>
</body>
</html>
`;
}

/** Nom de fichier tiré d'un titre : minuscules sans accents, mots séparés par des tirets. */
export function nomDeFichier(titre: string, extension: string): string {
  const base = titre
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80)
    .replace(/-+$/g, "");
  return `${base || "support"}.${extension}`;
}
