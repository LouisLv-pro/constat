import { describe, expect, it } from "vitest";
import {
  POLITIQUE,
  assemblerPage,
  nomDeFichier,
  serialiser,
  valeurCssSure,
  type Element,
  type Noeud,
} from "./exportHtml";

function el(
  balise: string,
  enfants: Noeud[] = [],
  attributs: [string, string][] = [],
  styles: [string, string][] = [],
): Element {
  return { balise, attributs, styles, enfants };
}

const texte = (t: string): Noeud => ({ texte: t });

function page(diapositives: Noeud[]): string {
  return assemblerPage({
    titre: "Ventes <2026>",
    diapositives,
    fond: "#f5f5f5",
    largeur: 1280,
    hauteur: 720,
  });
}

/** Une diapositive réaliste : texte, graphique SVG (avec xmlns et clip-path), logo. */
const DIAPO = el(
  "div",
  [
    el(
      "h2",
      [texte("Lyon dépasse Paris")],
      [["title", "Lyon dépasse Paris"]],
      [["font-size", "32px"]],
    ),
    el(
      "svg",
      [
        el("defs", [
          el("clipPath", [el("rect", [], [["width", "10"]])], [["id", "recharts1-clip"]]),
        ]),
        el(
          "g",
          [el("text", [el("title", [texte("Clermont-Ferrand")]), texte("Clermont…")])],
          [["clip-path", "url(#recharts1-clip)"]],
        ),
      ],
      [
        ["xmlns", "http://www.w3.org/2000/svg"],
        ["width", "768"],
        ["viewBox", "0 0 768 392"],
      ],
    ),
    el(
      "img",
      [],
      [
        ["src", "data:image/svg+xml;base64,PHN2Zz4="],
        ["alt", ""],
      ],
    ),
  ],
  [["data-diapo", ""]],
  [
    ["background-color", "rgb(255, 255, 255)"],
    ["width", "1280px"],
  ],
);

describe("page exportée", () => {
  it("ne contient ni script ni adresse http, et porte la politique complète", () => {
    const html = page([DIAPO]);
    expect(html).not.toMatch(/<script/i);
    expect(html).not.toMatch(/https?:/i);
    expect(html).toContain(
      `<meta http-equiv="Content-Security-Policy" content="${POLITIQUE.replace(/'/g, "'")}">`,
    );
    for (const directive of [
      "default-src 'none'",
      "style-src 'unsafe-inline'",
      "img-src data:",
      "font-src data:",
      "base-uri 'none'",
      "form-action 'none'",
    ]) {
      expect(html).toContain(directive);
    }
  });

  it("rend un libellé `<img onerror=x>` en texte, dans le corps comme dans un attribut et le titre", () => {
    const piege = "<img src=x onerror=alert(1)>";
    const html = assemblerPage({
      titre: piege,
      diapositives: [el("p", [texte(piege)], [["title", `"${piege}`]])],
      fond: "#fff",
      largeur: 1280,
      hauteur: 720,
    });
    expect(html).not.toContain("<img src=x");
    expect(html).toContain("&lt;img src=x onerror=alert(1)&gt;");
    expect(html).toContain('title="&quot;&lt;img src=x onerror=alert(1)&gt;"');
    expect(html).toContain("<title>&lt;img src=x onerror=alert(1)&gt;</title>");
  });

  it("écarte script, iframe, foreignObject et lien avec leur contenu", () => {
    const { corps } = serialiser([
      el("div", [
        el("script", [texte("alert(1)")]),
        el("iframe", [], [["src", "data:text/html,x"]]),
        el("svg", [el("foreignObject", [el("div", [texte("caché")])])]),
        el("a", [texte("cliquez")], [["href", "javascript:alert(1)"]]),
        texte("gardé"),
      ]),
    ]);
    expect(corps).not.toMatch(/script|iframe|foreignObject|<a|cliquez|caché|alert/i);
    expect(corps).toContain("gardé");
  });

  it("écarte les attributs d'événement, de style, de lien et d'espace de noms", () => {
    const { corps } = serialiser([
      el(
        "div",
        [],
        [
          ["onclick", "alert(1)"],
          ["style", "background:url(http://x)"],
          ["href", "http://x"],
          ["xmlns", "http://www.w3.org/2000/svg"],
          ["data-x", "1"],
          ["title", "javascript:alert(1)"],
        ],
      ),
    ]);
    expect(corps).toBe('<section class="page"><div></div></section>');
  });

  it("garde une image en données et une référence locale de découpe, refuse le reste", () => {
    const { corps } = serialiser([
      el("div", [
        el("img", [], [["src", "data:image/png;base64,iVBOR"]]),
        el("img", [], [["src", "https://exemple.fr/logo.png"]]),
        el("g", [], [["clip-path", "url(#recharts1-clip)"]]),
        el("g", [], [["fill", "url(http://x/#a)"]]),
      ]),
    ]);
    expect(corps).toContain('<img src="data:image/png;base64,iVBOR">');
    expect(corps).toContain("<img>");
    expect(corps).toContain('<g clip-path="url(#recharts1-clip)"></g>');
    expect(corps).not.toContain("exemple.fr");
    expect(corps).not.toContain("http");
  });

  it("déduplique les styles en classes d'une feuille en ligne", () => {
    const styles: [string, string][] = [
      ["color", "rgb(23, 23, 23)"],
      ["font-size", "14px"],
    ];
    const { corps, regles } = serialiser([
      el("div", [el("span", [], [], styles), el("span", [], [], styles)]),
    ]);
    expect(regles.split("\n")).toEqual([".e0{color:rgb(23, 23, 23);font-size:14px}"]);
    expect(corps.match(/class="e0"/g)).toHaveLength(2);
  });

  it("ne laisse aucune valeur CSS fermer la feuille ni charger une ressource", () => {
    const { regles } = serialiser([
      el(
        "div",
        [],
        [],
        [
          ["font-family", '"</style><script>alert(1)</script>", sans-serif'],
          ["background-image", "url(http://x)"],
          ["color", "red;}body{display:none"],
        ],
      ),
    ]);
    expect(regles).not.toContain("</style");
    expect(regles).not.toContain("http");
    expect(regles).not.toContain("display:none");
    expect(valeurCssSure("12px")).toBe("12px");
    expect(valeurCssSure("a\\;b")).toBeNull();
  });

  it("met une diapositive par page en paysage à l'impression, couleurs conservées", () => {
    const html = page([DIAPO, DIAPO]);
    expect(html).toContain("@page{size:1280px 720px;margin:0}");
    expect(html).toContain("break-after:page");
    expect(html).toContain("print-color-adjust:exact");
    expect(html.match(/<section class="page">/g)).toHaveLength(2);
  });
});

describe("nom du fichier exporté", () => {
  it("tire un nom sûr du titre", () => {
    expect(nomDeFichier("Ventes 2026 : Lyon porte la croissance", "html")).toBe(
      "ventes-2026-lyon-porte-la-croissance.html",
    );
    expect(nomDeFichier("../../etc/passwd", "html")).toBe("etc-passwd.html");
    expect(nomDeFichier("???", "pdf")).toBe("support.pdf");
  });
});
