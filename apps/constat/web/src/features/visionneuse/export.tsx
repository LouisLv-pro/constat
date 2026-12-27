// Export d'un support (spec 55), partie DOM : monte toutes les diapositives hors champ, à taille
// fixe en pixels, sans animation ni `ResponsiveContainer` (rendu statique), lit chaque élément
// en un arbre neutre avec ses styles calculés (variables de la marque résolues), puis laisse
// `exportHtml.ts` écrire la page. « PDF » imprime cette même page dans un cadre caché.

import { useEffect } from "react";
import { createRoot } from "react-dom/client";
import { telechargerBlob } from "@/lib/telechargement";
import { Diapositive } from "./composants/Diapositive";
import { useContextes } from "./Diaporama";
import { assemblerPage, BALISES_PERMISES, nomDeFichier, type Noeud } from "./exportHtml";
import { PageCompteRendu } from "./composants/PageCompteRendu";
import { HAUTEUR_DIAPO, LARGEUR_DIAPO, PAGE } from "./miseEnPage";
import { cleDiapositive } from "./navigation";
import { chargerPolices, policesDeMarque, policesEmbarquees } from "./polices";
import { jetonsDe, logoAffichable, variablesDeMarque } from "./theme";
import type { Pagination, Support } from "./types";

/** Propriétés lues sur un élément HTML (boîte, texte, couleurs). */
const PROPRIETES_HTML = [
  "display",
  "position",
  "top",
  "right",
  "bottom",
  "left",
  "z-index",
  "box-sizing",
  "width",
  "height",
  "min-width",
  "min-height",
  "max-width",
  "max-height",
  "margin-top",
  "margin-right",
  "margin-bottom",
  "margin-left",
  "padding-top",
  "padding-right",
  "padding-bottom",
  "padding-left",
  "flex-direction",
  "flex-wrap",
  "flex-grow",
  "flex-shrink",
  "flex-basis",
  "align-items",
  "align-self",
  "justify-content",
  "row-gap",
  "column-gap",
  "grid-template-columns",
  "grid-template-rows",
  "overflow-x",
  "overflow-y",
  "color",
  "background-color",
  "border-top-width",
  "border-right-width",
  "border-bottom-width",
  "border-left-width",
  "border-top-style",
  "border-right-style",
  "border-bottom-style",
  "border-left-style",
  "border-top-color",
  "border-right-color",
  "border-bottom-color",
  "border-left-color",
  "border-top-left-radius",
  "border-top-right-radius",
  "border-bottom-right-radius",
  "border-bottom-left-radius",
  "border-collapse",
  "table-layout",
  "font-family",
  "font-size",
  "font-weight",
  "font-style",
  "font-variant-numeric",
  "line-height",
  "letter-spacing",
  "text-align",
  "text-overflow",
  "text-wrap-style",
  "white-space-collapse",
  "text-wrap-mode",
  "word-break",
  "overflow-wrap",
  "-webkit-line-clamp",
  "-webkit-box-orient",
  "opacity",
  "box-shadow",
  "object-fit",
  "object-position",
  "vertical-align",
  "list-style-type",
  "visibility",
] as const;

/** Propriétés lues sur un élément SVG intérieur (la géométrie reste dans les attributs). */
const PROPRIETES_SVG = [
  "display",
  "visibility",
  "opacity",
  "fill",
  "fill-opacity",
  "stroke",
  "stroke-width",
  "stroke-dasharray",
  "stroke-opacity",
  "font-family",
  "font-size",
  "font-weight",
  "font-variant-numeric",
  "letter-spacing",
  "text-anchor",
  "dominant-baseline",
] as const;

/** La racine `<svg>` est une boîte HTML qui transmet aussi les propriétés SVG héritées. */
const PROPRIETES_RACINE_SVG = [
  ...PROPRIETES_HTML,
  ...PROPRIETES_SVG.filter((p) => !PROPRIETES_HTML.includes(p as never)),
];

/** Propriétés héritées : inutile de les répéter quand l'enfant a la valeur de son parent. */
const HERITEES = new Set<string>([
  "color",
  "font-family",
  "font-size",
  "font-weight",
  "font-style",
  "font-variant-numeric",
  "line-height",
  "letter-spacing",
  "text-align",
  "text-wrap-style",
  "white-space-collapse",
  "text-wrap-mode",
  "word-break",
  "overflow-wrap",
  "visibility",
  "list-style-type",
  "border-collapse",
  "fill",
  "fill-opacity",
  "stroke",
  "stroke-width",
  "stroke-dasharray",
  "stroke-opacity",
  "text-anchor",
  "dominant-baseline",
]);

const ATTRIBUTS_LUS = new Set([
  "src",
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

const NS_SVG = "http://www.w3.org/2000/svg";

/** Styles par défaut d'une balise, lus dans un document vierge (sans la feuille de l'app). */
class Defauts {
  private readonly cache = new Map<string, Map<string, string>>();
  private readonly cadre: HTMLIFrameElement;

  constructor() {
    this.cadre = document.createElement("iframe");
    this.cadre.setAttribute("aria-hidden", "true");
    this.cadre.style.cssText = "position:fixed;left:-10000px;top:0;width:10px;height:10px;border:0";
    document.body.append(this.cadre);
  }

  private get document(): Document {
    const doc = this.cadre.contentDocument;
    if (!doc) throw new Error("document vierge indisponible");
    return doc;
  }

  pour(element: globalThis.Element, proprietes: readonly string[]): Map<string, string> {
    const svg = element.namespaceURI === NS_SVG;
    const cle = `${svg ? "svg:" : ""}${element.localName}`;
    let defauts = this.cache.get(cle);
    if (!defauts) {
      const doc = this.document;
      const temoin = svg
        ? doc.createElementNS(NS_SVG, element.localName)
        : doc.createElement(element.localName);
      const hote =
        svg && element.localName !== "svg" ? doc.createElementNS(NS_SVG, "svg") : doc.body;
      hote.append(temoin);
      if (hote !== doc.body) doc.body.append(hote);
      const calcule = doc.defaultView?.getComputedStyle(temoin);
      defauts = new Map(proprietes.map((p) => [p, calcule?.getPropertyValue(p) ?? ""]));
      (hote === doc.body ? temoin : hote).remove();
      this.cache.set(cle, defauts);
    }
    return defauts;
  }

  /** Styles hérités au départ (ceux du `body` vierge), pour la racine d'une diapositive. */
  racine(): CSSStyleDeclaration | null {
    return this.document.defaultView?.getComputedStyle(this.document.body) ?? null;
  }

  liberer(): void {
    this.cadre.remove();
  }
}

const DIMENSIONS = new Set([
  "width",
  "height",
  "min-width",
  "min-height",
  "max-width",
  "max-height",
]);
const RE_BORD = /^border-(top|right|bottom|left)-(?:width|style|color)$/;

/**
 * Propriétés de taille déclarées pour un élément : par son style en ligne, ou par une règle des
 * feuilles de l'app qui le désigne (classes Tailwind `w-8`, `h-full`, `max-w-md`…).
 */
class Dimensions {
  private readonly regles: { selecteur: string; proprietes: string[] }[] = [];

  constructor() {
    for (const feuille of document.styleSheets) {
      let regles: CSSRuleList;
      try {
        regles = feuille.cssRules;
      } catch {
        continue;
      }
      this.parcourir(regles);
    }
  }

  private parcourir(regles: CSSRuleList): void {
    for (const regle of regles) {
      if (regle instanceof CSSMediaRule && !matchMedia(regle.conditionText).matches) continue;
      if (regle instanceof CSSStyleRule) {
        const proprietes = [...DIMENSIONS].filter((p) => regle.style.getPropertyValue(p) !== "");
        if (proprietes.length > 0 && !regle.selectorText.includes("::")) {
          this.regles.push({ selecteur: regle.selectorText, proprietes });
        }
      }
      if ("cssRules" in regle && regle.cssRules instanceof CSSRuleList)
        this.parcourir(regle.cssRules);
    }
  }

  declarees(element: globalThis.Element): Set<string> {
    const trouvees = new Set<string>();
    if (element instanceof HTMLElement) {
      for (const p of DIMENSIONS) if (element.style.getPropertyValue(p) !== "") trouvees.add(p);
    }
    for (const { selecteur, proprietes } of this.regles) {
      try {
        if (element.matches(selecteur)) for (const p of proprietes) trouvees.add(p);
      } catch {
        // Sélecteur relatif d'une règle imbriquée (`&…`) : ignoré.
      }
    }
    return trouvees;
  }
}

function lireElement(
  element: globalThis.Element,
  parent: CSSStyleDeclaration | null,
  defauts: Defauts,
  dimensions: Dimensions,
): Noeud | null {
  if (!BALISES_PERMISES.has(element.localName)) return null;
  const svg = element.namespaceURI === NS_SVG;
  const proprietes = !svg
    ? PROPRIETES_HTML
    : element.localName === "svg"
      ? PROPRIETES_RACINE_SVG
      : PROPRIETES_SVG;
  const calcule = getComputedStyle(element);
  const parDefaut = defauts.pour(element, proprietes);
  const declarees = svg ? null : dimensions.declarees(element);
  const styles: [string, string][] = [];
  for (const propriete of proprietes) {
    const valeur = calcule.getPropertyValue(propriete);
    if (valeur === "") continue;
    // Une taille calculée (largeur d'un texte en Geist) figerait la mise en page : seules les
    // tailles déclarées par une classe ou un style sont reprises, le reste se recalcule.
    if (declarees && DIMENSIONS.has(propriete) && !declarees.has(propriete)) continue;
    // Un bord de largeur nulle n'est pas écrit (son style « solid » seul en ferait un bord).
    const cote = RE_BORD.exec(propriete)?.[1];
    if (cote && calcule.getPropertyValue(`border-${cote}-width`) === "0px") continue;
    if (HERITEES.has(propriete) && parent && parent.getPropertyValue(propriete) === valeur)
      continue;
    if (!HERITEES.has(propriete) && parDefaut.get(propriete) === valeur) continue;
    styles.push([propriete, valeur]);
  }
  const attributs: [string, string][] = [];
  for (const { name, value } of element.attributes) {
    if (ATTRIBUTS_LUS.has(name)) attributs.push([name, value]);
  }
  const enfants: Noeud[] = [];
  for (const enfant of element.childNodes) {
    if (enfant.nodeType === Node.TEXT_NODE) {
      if (enfant.textContent) enfants.push({ texte: enfant.textContent });
    } else if (enfant instanceof globalThis.Element) {
      const lu = lireElement(enfant, calcule, defauts, dimensions);
      if (lu) enfants.push(lu);
    }
  }
  return { balise: element.localName, attributs, styles, enfants };
}

/** Diapositives montées pour l'export : statiques, à taille fixe. */
function MontageExport({
  support,
  logo,
  onPret,
}: {
  support: Support;
  logo: string | null;
  onPret: () => void;
}) {
  const variables = variablesDeMarque(support.marque);
  const contextes = useContextes(support, logo);
  useEffect(onPret, [onPret]);
  return (
    <>
      {support.diapositives.map((diapositive, i) => (
        <Diapositive
          key={cleDiapositive(diapositive)}
          diapositive={diapositive}
          contexte={contextes[i] ?? (contextes[0] as (typeof contextes)[number])}
          variables={variables}
          statique
        />
      ))}
    </>
  );
}

function images(nombre: number): Promise<void> {
  return new Promise((resolve) => {
    let reste = nombre;
    const suivante = () => (--reste <= 0 ? resolve() : requestAnimationFrame(suivante));
    requestAnimationFrame(suivante);
  });
}

/** Attend les polices du document (`document.fonts.ready`) ; sans cette API (jsdom), rien. */
async function policesPretes(doc: Document): Promise<void> {
  if ("fonts" in doc) await doc.fonts.ready;
}

/** Pages A4 montées pour l'export (spec 93). */
function MontageCompteRendu({
  support,
  logo,
  pagination,
  onPret,
}: {
  support: Support;
  logo: string | null;
  pagination: Pagination;
  onPret: () => void;
}) {
  const variables = variablesDeMarque(support.marque);
  useEffect(onPret, [onPret]);
  return (
    <>
      {pagination.pages.map((_, i) => (
        <PageCompteRendu
          key={i}
          support={support}
          logo={logo}
          pagination={pagination}
          index={i}
          variables={variables}
          statique
        />
      ))}
    </>
  );
}

/**
 * Page HTML autonome du support, styles en ligne, aucun script : toutes ses diapositives, ou les
 * pages A4 de `pagination` (spec 93).
 */
export async function construirePageExport(
  support: Support,
  logo: string | null,
  pagination: Pagination | null = null,
): Promise<string> {
  const logoSur = logoAffichable(logo);
  const largeur = pagination ? PAGE.largeur : LARGEUR_DIAPO;
  const hote = document.createElement("div");
  hote.setAttribute("aria-hidden", "true");
  hote.style.cssText = `position:fixed;left:-20000px;top:0;width:${largeur}px;pointer-events:none`;
  document.body.append(hote);
  const racine = createRoot(hote);
  const defauts = new Defauts();
  const dimensions = new Dimensions();
  const familles = policesDeMarque(support.marque);
  try {
    // Spec 88 : polices de la marque chargées avant la lecture des styles (mesures des textes).
    await chargerPolices(familles);
    await new Promise<void>((resolve) => {
      racine.render(
        pagination ? (
          <MontageCompteRendu
            support={support}
            logo={logoSur}
            pagination={pagination}
            onPret={resolve}
          />
        ) : (
          <MontageExport support={support} logo={logoSur} onPret={resolve} />
        ),
      );
    });
    // Recharts dessine ses axes au rendu suivant : quelques images suffisent.
    await images(3);
    await policesPretes(document);
    const depart = defauts.racine();
    const diapositives = [...hote.querySelectorAll(pagination ? "[data-page-a4]" : "[data-diapo]")]
      .map((element) => lireElement(element, depart, defauts, dimensions))
      .filter((n): n is Noeud => n !== null);
    const jetons = jetonsDe(support.marque);
    return assemblerPage({
      titre: support.titre,
      diapositives,
      fond: support.marque?.sombre ? "#000000" : jetons.surface,
      largeur,
      hauteur: pagination ? PAGE.hauteur : HAUTEUR_DIAPO,
      reductionA4: pagination ? PAGE.impression : undefined,
      polices: await policesEmbarquees(familles),
    });
  } finally {
    racine.unmount();
    hote.remove();
    defauts.liberer();
  }
}

/** « Diaporama (HTML) » ou « Compte rendu (HTML) » : télécharge la page autonome. */
export async function exporterDiaporamaHtml(
  support: Support,
  logo: string | null,
  pagination: Pagination | null = null,
): Promise<void> {
  const page = await construirePageExport(support, logo, pagination);
  telechargerBlob(
    new Blob([page], { type: "text/html;charset=utf-8" }),
    nomDeFichier(support.titre, "html"),
  );
}

/**
 * « PDF » : la même page dans un cadre caché, une diapositive par page en paysage (ou les pages A4
 * de `pagination`), puis la boîte d'impression du navigateur (« Enregistrer au format PDF »).
 */
export async function imprimerPdf(
  support: Support,
  logo: string | null,
  pagination: Pagination | null = null,
): Promise<void> {
  const page = await construirePageExport(support, logo, pagination);
  // `afterprint` ne vient pas partout (navigateur sans tête) : un cadre resté d'une impression
  // précédente est retiré ici.
  for (const ancien of document.querySelectorAll("iframe[data-impression-support]"))
    ancien.remove();
  const cadre = document.createElement("iframe");
  cadre.setAttribute("data-impression-support", "");
  cadre.setAttribute("aria-hidden", "true");
  cadre.title = "Impression du support";
  cadre.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0";
  await new Promise<void>((resolve) => {
    cadre.addEventListener("load", () => resolve(), { once: true });
    cadre.srcdoc = page;
    document.body.append(cadre);
  });
  const fenetre = cadre.contentWindow;
  if (!fenetre) {
    cadre.remove();
    return;
  }
  // Spec 88 : les @font-face en data: du cadre décodés avant l'impression.
  await policesPretes(fenetre.document);
  fenetre.addEventListener("afterprint", () => cadre.remove(), { once: true });
  fenetre.focus();
  fenetre.print();
}
