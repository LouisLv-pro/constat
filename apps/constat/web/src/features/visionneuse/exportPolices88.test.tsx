// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { construirePageExport } from "./export";
import { assemblerPage } from "./exportHtml";
import type { Support } from "./types";

// Spec 88 : l'export HTML embarque en `data:` les fichiers des polices de la marque
// (`OptionsPage.polices`), dans la politique actuelle (`font-src data:`), sans aucune URL externe.
// Une police embarquée hors du jeu, d'une graisse autre que 400 ou 600, ou au base64 invalide est
// écartée (contrat de livraison). Ce fichier n'importe pas `./polices` : les polices embarquées
// sont écrites à la main.

const BASE64 = "d09GMgD/";

type Police = { famille: string; poids: number; donnees: string };

function page(polices: Police[]): string {
  // `polices` n'existe pas encore dans `OptionsPage` : le test fixe la forme du contrat.
  const options = {
    titre: "Orvane",
    diapositives: [],
    fond: "#f5f5f5",
    largeur: 1280,
    hauteur: 720,
    polices,
  } as Parameters<typeof assemblerPage>[0];
  return assemblerPage(options);
}

function facesDe(html: string): string[] {
  return html.match(/@font-face\{[^}]*\}/g) ?? [];
}

/** Toute ressource de la page reste dans la page : data:, ou référence interne #. */
function urlsExternes(html: string): string[] {
  const urls = [...html.matchAll(/url\(\s*['"]?([^)'"]*)/g)].map((m) => m[1] ?? "");
  const attributs = [...html.matchAll(/\s(?:src|href)="([^"]*)"/g)].map((m) => m[1] ?? "");
  return [...urls, ...attributs].filter((u) => !u.startsWith("data:") && !u.startsWith("#"));
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("assemblerPage et polices embarquées", () => {
  // Bug attrapé : l'export retombe sur system-ui faute de @font-face, ou écrit les polices avec
  // une URL que la politique `font-src data:` bloquerait.
  it("écrit un @font-face en data:font/woff2 par police embarquée", () => {
    const html = page([
      { famille: "Fraunces", poids: 400, donnees: BASE64 },
      { famille: "Fraunces", poids: 600, donnees: BASE64 },
    ]);

    const faces = facesDe(html);
    expect(faces).toHaveLength(2);
    for (const poids of [400, 600]) {
      expect(
        faces.some(
          (f) =>
            f.includes('font-family:"Fraunces"') &&
            f.includes(`font-weight:${poids}`) &&
            f.includes(`url(data:font/woff2;base64,${BASE64})`),
        ),
        String(poids),
      ).toBe(true);
    }
    expect(urlsExternes(html)).toEqual([]);
    expect(html).toContain("font-src data:");
  });

  // Bug attrapé : un nom de famille ou des données venues du support recopiés tels quels dans la
  // feuille de style (fermeture de la règle, injection de CSS ou d'une URL distante).
  it("écarte une police hors du jeu, une graisse hors 400 et 600 et un base64 invalide", () => {
    const html = page([
      { famille: "Fraunces", poids: 400, donnees: BASE64 },
      { famille: "Comic Neue", poids: 400, donnees: BASE64 },
      { famille: 'Fraunces";}body{background:url(https://x.test/a)}', poids: 400, donnees: BASE64 },
      { famille: "Inter", poids: 700, donnees: BASE64 },
      { famille: "Inter", poids: 400, donnees: "pas du base64 !" },
      { famille: "Inter", poids: 400, donnees: 'AAAA) format("woff2")}body{color:red' },
    ]);

    const faces = facesDe(html);
    expect(faces).toHaveLength(1);
    expect(faces[0]).toContain('font-family:"Fraunces"');
    expect(html).not.toContain("Comic Neue");
    expect(html).not.toContain("x.test");
    expect(urlsExternes(html)).toEqual([]);
  });

  // Bug attrapé : une police valide écartée avec les invalides de la même liste.
  it("garde les polices valides à côté de celles qu'il écarte", () => {
    const html = page([
      { famille: "Inter", poids: 700, donnees: BASE64 },
      { famille: "Inter", poids: 600, donnees: BASE64 },
    ]);

    const faces = facesDe(html);
    expect(faces).toHaveLength(1);
    expect(faces[0]).toContain("font-weight:600");
  });
});

// --- Export complet d'un support Orvane ------------------------------------------------------

const ORVANE: Support = {
  format: 1,
  titre: "Bilan Orvane",
  sous_titre: null,
  marque: {
    nom: "Orvane",
    sombre: false,
    couleurs: { primary: "#155D4B", accent: "#C98A1B", text: "#1B1F1D", background: "#FFFDF8" },
    polices: { heading: "Fraunces", body: "Inter" },
    series: ["#155D4B", "#C5871A", "#2F74D0", "#D0561B", "#C7457C"],
    logo: null,
  },
  diapositives: [
    { gabarit: "couverture", chemin: "couverture" },
    { gabarit: "conclusion", chemin: "conclusion", actions: ["Ouvrir deux boutiques."] },
  ],
} as unknown as Support;

describe("construirePageExport", () => {
  // Critère de la spec : l'export HTML d'un support Orvane porte un @font-face en data: pour
  // Fraunces et Inter, et aucune URL externe. Seul le réseau est simulé (`fetch` des fichiers
  // locaux). Bug attrapé : `construirePageExport` qui ne passe pas `polices` à `assemblerPage`,
  // ou qui embarque une autre police que celles de la marque.
  it("embarque Fraunces et Inter d'un support Orvane, sans URL externe", async () => {
    const demandees: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (entree: unknown) => {
        demandees.push(String(entree));
        const octets = new Uint8Array([0x77, 0x4f, 0x46, 0x32, 0x00, 0xff]).buffer;
        return { ok: true, status: 200, arrayBuffer: async () => octets } as unknown as Response;
      }),
    );

    const html = await construirePageExport(ORVANE, null);

    const faces = facesDe(html);
    for (const famille of ["Fraunces", "Inter"]) {
      expect(
        faces.some(
          (f) =>
            f.includes(`font-family:"${famille}"`) &&
            f.includes(`url(data:font/woff2;base64,${BASE64})`),
        ),
        famille,
      ).toBe(true);
    }
    expect(faces.every((f) => /"(Fraunces|Inter)"/.test(f))).toBe(true);
    expect(urlsExternes(html)).toEqual([]);
    expect(demandees.length).toBeGreaterThan(0);
    for (const url of demandees) expect(url, url).not.toMatch(/^(https?:)?\/\//);
  });
});
