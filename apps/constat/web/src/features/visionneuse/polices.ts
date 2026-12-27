// Jeu de polices libres de la marque (spec 88, décision 0026) : douze familles des paquets
// `@fontsource`, servies en local. Chaque fichier (sous-ensemble latin, graisses 400 et 600) est
// chargé à la demande par un import dynamique `?url` : il sort du bundle initial et n'est
// demandé que par un support dont la marque nomme la police. Aucun appel réseau externe.

import type { Marque } from "./types";

export const POLICES = [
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
] as const;

export type Police = (typeof POLICES)[number];
export type Poids = 400 | 600;

const GRAISSES: readonly Poids[] = [400, 600];

/** Une police à écrire en `data:` dans l'export HTML. */
export interface PoliceEmbarquee {
  famille: string;
  poids: Poids;
  /** Fichier woff2 en base64. */
  donnees: string;
}

type Fichier = () => Promise<{ default: string }>;

// Table explicite : Vite ne découpe en fichiers à la demande que des chemins littéraux.
const FICHIERS: Record<Police, Record<Poids, Fichier>> = {
  Inter: {
    400: () => import("@fontsource/inter/files/inter-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/inter/files/inter-latin-600-normal.woff2?url"),
  },
  Fraunces: {
    400: () => import("@fontsource/fraunces/files/fraunces-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/fraunces/files/fraunces-latin-600-normal.woff2?url"),
  },
  "Playfair Display": {
    400: () =>
      import("@fontsource/playfair-display/files/playfair-display-latin-400-normal.woff2?url"),
    600: () =>
      import("@fontsource/playfair-display/files/playfair-display-latin-600-normal.woff2?url"),
  },
  Lora: {
    400: () => import("@fontsource/lora/files/lora-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/lora/files/lora-latin-600-normal.woff2?url"),
  },
  Merriweather: {
    400: () => import("@fontsource/merriweather/files/merriweather-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/merriweather/files/merriweather-latin-600-normal.woff2?url"),
  },
  "Source Serif 4": {
    400: () => import("@fontsource/source-serif-4/files/source-serif-4-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/source-serif-4/files/source-serif-4-latin-600-normal.woff2?url"),
  },
  "DM Sans": {
    400: () => import("@fontsource/dm-sans/files/dm-sans-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/dm-sans/files/dm-sans-latin-600-normal.woff2?url"),
  },
  Montserrat: {
    400: () => import("@fontsource/montserrat/files/montserrat-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/montserrat/files/montserrat-latin-600-normal.woff2?url"),
  },
  Poppins: {
    400: () => import("@fontsource/poppins/files/poppins-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/poppins/files/poppins-latin-600-normal.woff2?url"),
  },
  "IBM Plex Sans": {
    400: () => import("@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-600-normal.woff2?url"),
  },
  "Space Grotesk": {
    400: () => import("@fontsource/space-grotesk/files/space-grotesk-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/space-grotesk/files/space-grotesk-latin-600-normal.woff2?url"),
  },
  "Work Sans": {
    400: () => import("@fontsource/work-sans/files/work-sans-latin-400-normal.woff2?url"),
    600: () => import("@fontsource/work-sans/files/work-sans-latin-600-normal.woff2?url"),
  },
};

function cle(nom: string): string {
  return nom.trim().replace(/\s+/g, " ").toLowerCase();
}

const PAR_CLE = new Map<string, Police>(POLICES.map((p) => [cle(p), p]));

/** Le nom canonique d'une police du jeu (casse et espaces ignorés), sinon `null`. */
export function policeDisponible(nom: unknown): Police | null {
  return typeof nom === "string" ? (PAR_CLE.get(cle(nom)) ?? null) : null;
}

/** Polices du jeu nommées par la marque (titres puis texte), sans doublon. */
export function policesDeMarque(marque: Marque | null): Police[] {
  const noms = [marque?.polices.heading, marque?.polices.body].map(policeDisponible);
  return [...new Set(noms.filter((p): p is Police => p !== null))];
}

/** Adresses locales des fichiers woff2 (400 et 600) d'une police du jeu ; vide hors du jeu. */
export async function urlsPolice(famille: string): Promise<{ poids: Poids; url: string }[]> {
  const police = policeDisponible(famille);
  if (police === null) return [];
  const fichiers = FICHIERS[police];
  return Promise.all(
    GRAISSES.map(async (poids) => ({ poids, url: (await fichiers[poids]()).default })),
  );
}

// Une face par police et graisse, ajoutée une seule fois à `document.fonts`.
const chargees = new Map<string, Promise<void>>();

function chargerFace(famille: Police, poids: Poids, url: string): Promise<void> {
  const cleFace = `${famille} ${poids}`;
  let charge = chargees.get(cleFace);
  if (!charge) {
    const face = new FontFace(famille, `url(${JSON.stringify(url)}) format("woff2")`, {
      style: "normal",
      weight: String(poids),
    });
    charge = face.load().then(
      (chargee) => {
        document.fonts.add(chargee);
      },
      () => {
        // Fichier illisible : la pile de DESIGN.md (Geist) prend le relais ; on réessaiera.
        chargees.delete(cleFace);
      },
    );
    chargees.set(cleFace, charge);
  }
  return charge;
}

/**
 * Charge les graisses 400 et 600 des polices par l'API FontFace. Sans FontFace ni
 * `document.fonts` (jsdom), ne fait rien. Ne rejette jamais.
 */
export async function chargerPolices(familles: string[]): Promise<void> {
  if (typeof FontFace === "undefined" || typeof document === "undefined" || !("fonts" in document))
    return;
  const polices = [...new Set(familles.map(policeDisponible))].filter(
    (p): p is Police => p !== null,
  );
  await Promise.all(
    polices.map(async (famille) => {
      const urls = await urlsPolice(famille).catch(() => []);
      await Promise.all(urls.map(({ poids, url }) => chargerFace(famille, poids, url)));
    }),
  );
}

async function lireFichier(url: string): Promise<ArrayBuffer> {
  const reponse = await fetch(url);
  if (!reponse.ok) throw new Error(`Police illisible (${reponse.status}) : ${url}`);
  return reponse.arrayBuffer();
}

function base64(octets: ArrayBuffer): string {
  const vue = new Uint8Array(octets);
  const morceaux: string[] = [];
  // Par tranches : `String.fromCharCode(...)` sur tout un fichier déborderait la pile.
  for (let i = 0; i < vue.length; i += 0x8000)
    morceaux.push(String.fromCharCode(...vue.subarray(i, i + 0x8000)));
  return btoa(morceaux.join(""));
}

/**
 * Fichiers des polices du jeu en base64, pour l'export HTML. Un fichier illisible est sauté :
 * l'export sort quand même, cette graisse retombant sur la pile de DESIGN.md.
 */
export async function policesEmbarquees(
  familles: string[],
  lire: (url: string) => Promise<ArrayBuffer> = lireFichier,
): Promise<PoliceEmbarquee[]> {
  const polices = [...new Set(familles.map(policeDisponible))].filter(
    (p): p is Police => p !== null,
  );
  const lues = await Promise.all(
    polices.map(async (famille) => {
      const urls = await urlsPolice(famille);
      return Promise.all(
        urls.map(async ({ poids, url }): Promise<PoliceEmbarquee | null> => {
          try {
            return { famille, poids, donnees: base64(await lire(url)) };
          } catch {
            return null;
          }
        }),
      );
    }),
  );
  return lues.flat().filter((p): p is PoliceEmbarquee => p !== null);
}
