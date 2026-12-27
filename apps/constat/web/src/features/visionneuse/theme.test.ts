import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  JETONS,
  PILE_SANS,
  contraste,
  couleurValide,
  logoAffichable,
  melanger,
  policeCitee,
  variablesDeMarque,
} from "./theme";
import type { Marque } from "./types";

function marque(partielle: Partial<Marque> = {}): Marque {
  return {
    nom: "Acme",
    sombre: false,
    couleurs: {},
    polices: {},
    series: [],
    logo: null,
    ...partielle,
  };
}

/** Lit un groupe de couleurs (`colors` ou `colors-dark`) de l'en-tête de DESIGN.md. */
function groupeDesign(nom: string): Record<string, string> {
  const texte = readFileSync(new URL("../../../../../../DESIGN.md", import.meta.url), "utf8");
  const bloc = texte.split(`\n${nom}:\n`)[1]?.split(/\n\S/)[0] ?? "";
  return Object.fromEntries(
    [...bloc.matchAll(/^ {2}([a-z0-9-]+): "(#[0-9a-fA-F]{6})"$/gm)].map((m) => [
      m[1],
      m[2]?.toLowerCase(),
    ]),
  );
}

describe("jetons par défaut", () => {
  it("recopient fidèlement DESIGN.md, en clair et en sombre", () => {
    const clair = groupeDesign("colors");
    const sombre = groupeDesign("colors-dark");
    for (const [jetons, groupe, suffixe] of [
      [JETONS.clair, clair, ""],
      [JETONS.sombre, sombre, "-dark"],
    ] as const) {
      expect(jetons.canvas).toBe(groupe["canvas"]);
      expect(jetons.surface).toBe(groupe["canvas-soft-2"]);
      expect(jetons.ink).toBe(groupe["ink"]);
      expect(jetons.body).toBe(groupe["body"]);
      expect(jetons.mute).toBe(groupe["mute"]);
      expect(jetons.hairline).toBe(groupe["hairline"]);
      expect(jetons.primary).toBe(groupe["primary"]);
      expect(jetons.onPrimary).toBe(groupe["on-primary"]);
      expect(jetons.link).toBe(groupe["link"]);
      // Couverture : primaire et texte sur primaire en clair, fond de page et encre en sombre.
      expect([jetons.couverture, jetons.surCouverture]).toEqual(
        suffixe === ""
          ? [groupe["primary"], groupe["on-primary"]]
          : [groupe["canvas-soft"], groupe["ink"]],
      );
      expect(jetons.series).toEqual([1, 2, 3, 4, 5].map((i) => groupe[`series-${i}${suffixe}`]));
      expect(jetons.serieAttenuee).toBe(groupe[`series-muted${suffixe}`]);
      expect(jetons.favorable).toBe(groupe[`trend-favorable${suffixe}`]);
      expect(jetons.defavorable).toBe(groupe[`trend-unfavorable${suffixe}`]);
      expect(jetons.neutre).toBe(groupe[`trend-neutral${suffixe}`]);
    }
  });

  it("gardent chaque couleur de série lisible sur le fond (contraste d'au moins 3)", () => {
    for (const jetons of [JETONS.clair, JETONS.sombre]) {
      for (const couleur of jetons.series)
        expect(contraste(couleur, jetons.canvas)).toBeGreaterThanOrEqual(3);
    }
  });
});

describe("variablesDeMarque", () => {
  it("sans marque, pose les jetons clairs par défaut", () => {
    const v = variablesDeMarque(null);
    expect(v["--color-canvas"]).toBe("#ffffff");
    expect(v["--color-ink"]).toBe("#171717");
    expect(v["--chart-1"]).toBe(JETONS.clair.series[0]);
    expect(v["--chart-5"]).toBe(JETONS.clair.series[4]);
    expect(v["--font-heading"]).toBe(PILE_SANS);
  });

  it("une marque sombre sans couleur prend les jetons sombres, quel que soit le thème de l'app", () => {
    const v = variablesDeMarque(marque({ sombre: true }));
    expect(v["--color-canvas"]).toBe(JETONS.sombre.canvas);
    expect(v["--color-ink"]).toBe(JETONS.sombre.ink);
    expect(v["--chart-1"]).toBe(JETONS.sombre.series[0]);
    expect(v["--color-trend-unfavorable"]).toBe(JETONS.sombre.defavorable);
  });

  it("pose fond, texte, primaire, accent et la palette de la marque", () => {
    const v = variablesDeMarque(
      marque({
        couleurs: { primary: "#0B3D91", text: "#1A1A2E", background: "#FFF", accent: "#E4002B" },
        series: ["#0B3D91", "#E4002B", "#3D6FC4"],
      }),
    );
    expect(v["--color-primary"]).toBe("#0b3d91");
    expect(v["--color-canvas"]).toBe("#ffffff");
    expect(v["--color-ink"]).toBe("#1a1a2e");
    // Spec 87 : une seule couleur d'accent dans le support, `link` prend la valeur de `series-1`.
    expect(v["--color-link"]).toBe("#0b3d91");
    expect([1, 2, 3, 4, 5].map((i) => v[`--chart-${i}`])).toEqual([
      "#0b3d91",
      "#e4002b",
      "#3d6fc4",
      JETONS.clair.series[3],
      JETONS.clair.series[4],
    ]);
    // Le texte sur la primaire bleu foncé est le fond blanc, pas le texte foncé.
    expect(v["--color-on-primary"]).toBe("#ffffff");
  });

  it("ne prend jamais les couleurs de sens de la marque", () => {
    const v = variablesDeMarque(marque({ couleurs: { primary: "#00AA00", accent: "#FF0000" } }));
    expect(v["--color-trend-favorable"]).toBe(JETONS.clair.favorable);
    expect(v["--color-trend-unfavorable"]).toBe(JETONS.clair.defavorable);
    expect(v["--color-series-muted"]).toBe(JETONS.clair.serieAttenuee);
  });

  it("écarte une couleur ou une police qui pourrait sortir de sa déclaration CSS", () => {
    const v = variablesDeMarque(
      marque({
        couleurs: { primary: "red; background: url(http://x)", text: "#12345" },
        polices: { heading: 'Evil"; } body { display:none', body: "IBM Plex Sans" },
        series: ["url(http://x)", "#ABC"],
      }),
    );
    expect(v["--color-primary"]).toBe(JETONS.clair.primary);
    expect(v["--color-ink"]).toBe(JETONS.clair.ink);
    expect(v["--font-heading"]).toBe(`"IBM Plex Sans", ${PILE_SANS}`);
    expect(v["--font-sans"]).toBe(`"IBM Plex Sans", ${PILE_SANS}`);
    expect(v["--chart-1"]).toBe("#aabbcc");
    expect(Object.values(v).join(" ")).not.toMatch(/url\(|;|\}/);
  });

  it("met la police des titres devant la pile de DESIGN.md", () => {
    const v = variablesDeMarque(marque({ polices: { heading: "Source Serif 4", body: "Inter" } }));
    expect(v["--font-heading"]).toBe(`"Source Serif 4", ${PILE_SANS}`);
    expect(v["--font-sans"]).toBe(`"Inter", ${PILE_SANS}`);
  });
});

describe("logo", () => {
  it("n'accepte qu'une adresse data: d'image PNG ou SVG", () => {
    expect(logoAffichable("data:image/svg+xml;base64,PHN2Zz4=")).toBe(
      "data:image/svg+xml;base64,PHN2Zz4=",
    );
    expect(logoAffichable("data:image/png;base64,iVBOR")).toBe("data:image/png;base64,iVBOR");
    expect(logoAffichable("https://exemple.fr/logo.png")).toBeNull();
    expect(logoAffichable("data:text/html;base64,PHNjcmlwdD4=")).toBeNull();
    expect(logoAffichable("javascript:alert(1)")).toBeNull();
    expect(logoAffichable(null)).toBeNull();
  });
});

describe("outils de couleur", () => {
  it("normalise #RGB et refuse le reste", () => {
    expect(couleurValide("#AbC")).toBe("#aabbcc");
    expect(couleurValide(" #0B3D91 ")).toBe("#0b3d91");
    expect(couleurValide("blue")).toBeNull();
    expect(couleurValide(12)).toBeNull();
  });

  it("mélange en sRGB et mesure le contraste WCAG", () => {
    expect(melanger("#000000", "#ffffff", 0.5)).toBe("#808080");
    expect(contraste("#000000", "#ffffff")).toBeCloseTo(21, 5);
  });

  it("cite un nom de police sûr et refuse les guillemets", () => {
    expect(policeCitee("Space Grotesk")).toBe('"Space Grotesk"');
    expect(policeCitee('A"B')).toBeNull();
    expect(policeCitee("")).toBeNull();
  });

  it("accepte les lettres Unicode et refuse tout signe qui sortirait de la feuille de style", () => {
    expect(policeCitee("Söhne")).toBe('"Söhne"');
    expect(policeCitee("IBM Plex Sans")).toBe('"IBM Plex Sans"');
    expect(policeCitee("Inter_Tight-2.0")).toBe('"Inter_Tight-2.0"');
    expect(policeCitee("x; } body {")).toBeNull();
    expect(policeCitee("</style>")).toBeNull();
    expect(policeCitee("L'Oréal")).toBeNull();
    expect(policeCitee("a".repeat(60))).not.toBeNull();
    expect(policeCitee("a".repeat(61))).toBeNull();
  });
});
