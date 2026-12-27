import { describe, expect, it } from "vitest";
import { assemblerPage } from "./exportHtml";
import {
  POLICES,
  policeDisponible,
  policesDeMarque,
  policesEmbarquees,
  urlsPolice,
} from "./polices";
import type { Marque } from "./types";

// Spec 88 : jeu de polices libres servi en local (paquets @fontsource), embarqué en `data:` dans
// l'export HTML. Interfaces fixées par le contrat de livraison : `POLICES`, `policeDisponible`,
// `policesDeMarque`, `urlsPolice`, `policesEmbarquees(familles, lire)`.

const JEU = [
  "Inter",
  "Fraunces",
  "Playfair Display",
  "Lora",
  "Merriweather",
  "Source Serif 4",
  "DM Sans",
  "Montserrat",
  "Poppins",
  "IBM Plex Sans",
  "Space Grotesk",
  "Work Sans",
];

// Octets factices d'un woff2 : l'important est leur passage en base64 dans un @font-face.
const OCTETS = [0x77, 0x4f, 0x46, 0x32, 0x00, 0xff];
const BASE64 = "d09GMgD/";

function lecteur(urls: string[] = []) {
  return async (url: string): Promise<ArrayBuffer> => {
    urls.push(url);
    return new Uint8Array(OCTETS).buffer;
  };
}

function marque(polices: Marque["polices"]): Marque {
  return { nom: "Orvane", sombre: false, couleurs: {}, polices, series: [], logo: null };
}

const EXTERNE = /^(https?:)?\/\//;

describe("jeu de polices", () => {
  // Bug attrapé : une police de la spec oubliée (elle retomberait sur Geist), ou une police hors
  // de la spec ajoutée sans paquet installé.
  it("contient exactement les douze polices de la spec", () => {
    expect([...POLICES].sort()).toEqual([...JEU].sort());
  });

  // Bug attrapé : « fraunces » saisi en minuscules dans le DESIGN.md d'une marque traité comme
  // une police inconnue, ou le nom brut (mal cassé) passé au CSS au lieu du nom canonique.
  it("reconnaît une police du jeu sans tenir compte de la casse ni des espaces autour", () => {
    expect(policeDisponible("Fraunces")).toBe("Fraunces");
    expect(policeDisponible("fraunces")).toBe("Fraunces");
    expect(policeDisponible("FRAUNCES")).toBe("Fraunces");
    expect(policeDisponible("  ibm plex sans  ")).toBe("IBM Plex Sans");
    expect(policeDisponible("source serif 4")).toBe("Source Serif 4");
  });

  // Bug attrapé : toute police acceptée (le navigateur retomberait sans le dire sur une police
  // système), ou une valeur non textuelle qui fait planter le thème.
  it("rend null pour une police hors du jeu, vide ou non textuelle", () => {
    expect(policeDisponible("Comic Neue")).toBeNull();
    expect(policeDisponible("Söhne")).toBeNull();
    expect(policeDisponible("Geist")).toBeNull();
    expect(policeDisponible("")).toBeNull();
    expect(policeDisponible(null)).toBeNull();
    expect(policeDisponible(42)).toBeNull();
  });

  // Bug attrapé : la police de titre seule chargée (le corps d'Orvane en Inter retomberait sur
  // Geist), un doublon chargé deux fois, ou une police hors du jeu demandée aux paquets.
  it("donne les polices du jeu nommées par la marque, sans doublon", () => {
    expect(policesDeMarque(marque({ heading: "Fraunces", body: "Inter" }))).toEqual([
      "Fraunces",
      "Inter",
    ]);
    expect(policesDeMarque(marque({ heading: "fraunces", body: "Fraunces" }))).toEqual([
      "Fraunces",
    ]);
    expect(policesDeMarque(marque({ heading: "Comic Neue", body: "Inter" }))).toEqual(["Inter"]);
    expect(policesDeMarque(marque({}))).toEqual([]);
    expect(policesDeMarque(null)).toEqual([]);
  });

  // Bug attrapé : un fichier pris sur un CDN (réseau à l'affichage), une seule graisse, ou le
  // fichier d'une autre police.
  it("sert les graisses 400 et 600 d'une police depuis des fichiers woff2 locaux", async () => {
    const urls = await urlsPolice("Fraunces");

    expect(urls.map((u) => u.poids).sort()).toEqual([400, 600]);
    for (const { poids, url } of urls) {
      expect(url, url).not.toMatch(EXTERNE);
      expect(url, url).toMatch(/fraunces/i);
      expect(url, url).toContain(String(poids));
      expect(url, url).toMatch(/\.woff2(\?|$)/);
    }
  });
});

describe("polices embarquées", () => {
  // Bug attrapé : octets mal encodés (base64 d'une chaîne au lieu des octets), graisse 600
  // oubliée, ou fichiers lus sur le réseau.
  it("lit les fichiers locaux de chaque graisse et les encode en base64", async () => {
    const urls: string[] = [];
    const polices = await policesEmbarquees(["Fraunces", "Inter"], lecteur(urls));

    const cles = polices.map((p) => `${p.famille} ${p.poids}`).sort();
    expect(cles).toEqual(["Fraunces 400", "Fraunces 600", "Inter 400", "Inter 600"]);
    for (const p of polices) expect(p.donnees).toBe(BASE64);
    expect(urls).toHaveLength(4);
    for (const url of urls) expect(url, url).not.toMatch(EXTERNE);
  });

  // Bug attrapé : une police hors du jeu demandée quand même (fichier inexistant, export cassé).
  it("ne lit rien pour une police hors du jeu", async () => {
    const urls: string[] = [];
    expect(await policesEmbarquees(["Comic Neue"], lecteur(urls))).toEqual([]);
    expect(urls).toEqual([]);
  });

  // Critère : l'export d'un support Orvane porte un @font-face en data: pour Fraunces et Inter.
  // Bug attrapé : polices lues mais jamais écrites dans la page, ou écrites avec une URL.
  it("donnent à la page exportée un @font-face en data: pour Fraunces et pour Inter", async () => {
    const familles = policesDeMarque(marque({ heading: "Fraunces", body: "Inter" }));
    const html = assemblerPage({
      titre: "Orvane",
      diapositives: [],
      fond: "#f5f5f5",
      largeur: 1280,
      hauteur: 720,
      polices: await policesEmbarquees(familles, lecteur()),
    });

    for (const famille of ["Fraunces", "Inter"]) {
      for (const poids of [400, 600]) {
        const regle = new RegExp(
          `@font-face\\{[^}]*font-family:\\s*"${famille}"[^}]*font-weight:\\s*${poids}[^}]*` +
            `src:\\s*url\\(data:font/woff2;base64,${BASE64.replace("/", "\\/")}\\)`,
        );
        expect(html, `${famille} ${poids}`).toMatch(regle);
      }
    }
    for (const url of html.match(/url\([^)]*\)/g) ?? []) {
      expect(url).toMatch(/^url\(data:font\/woff2;base64,/);
    }
  });
});
