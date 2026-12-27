import { ajouterSource, type ResultatSource } from "@/lib/projets";

// Spec 49, « Collage tabulaire » : un long texte qui a la forme d'un tableau n'est pas inséré tel
// quel dans la saisie. Ce module décide (détection), convertit (CSV) et tient l'état de la boîte
// (contrôleur). Un texte collé reste du texte : il n'est jamais interprété ni exécuté.

export const SEUIL_COLLAGE = 4000;
export const LIGNES_MIN_TABLEAU = 5;

export type SeparateurTableau = "\t" | ";" | ",";
const SEPARATEURS: readonly SeparateurTableau[] = ["\t", ";", ","];

export interface DetectionTableau {
  separateur: SeparateurTableau;
  lignes: number;
  colonnes: number;
}

export interface CollageEnAttente extends DetectionTableau {
  texte: string;
}

function lignesDe(texte: string): string[] {
  const lignes = texte.replace(/\r\n?/g, "\n").split("\n");
  while (lignes.length > 0 && lignes[lignes.length - 1]?.trim() === "") lignes.pop();
  return lignes;
}

function compter(ligne: string, separateur: string): number {
  return ligne.split(separateur).length - 1;
}

/** Plus de `seuil` caractères, au moins 5 lignes, le même nombre (non nul) de séparateurs partout. */
export function detecterCollageTabulaire(
  texte: string,
  seuil: number = SEUIL_COLLAGE,
): DetectionTableau | null {
  if (texte.length <= seuil) return null;
  const lignes = lignesDe(texte);
  if (lignes.length < LIGNES_MIN_TABLEAU) return null;
  for (const separateur of SEPARATEURS) {
    const attendu = compter(lignes[0] ?? "", separateur);
    if (attendu === 0) continue;
    if (lignes.every((ligne) => compter(ligne, separateur) === attendu)) {
      return { separateur, lignes: lignes.length, colonnes: attendu + 1 };
    }
  }
  return null;
}

/** Découpe une ligne en respectant les guillemets d'un tableur (`"Nord, Est"`, `""` échappé). */
function decouper(ligne: string, separateur: string): string[] {
  const champs: string[] = [];
  let courant = "";
  let entreGuillemets = false;
  for (let i = 0; i < ligne.length; i++) {
    const c = ligne.charAt(i);
    if (entreGuillemets) {
      if (c === '"' && ligne.charAt(i + 1) === '"') {
        courant += '"';
        i++;
      } else if (c === '"') entreGuillemets = false;
      else courant += c;
    } else if (c === '"' && courant === "") entreGuillemets = true;
    else if (c === separateur) {
      champs.push(courant);
      courant = "";
    } else courant += c;
  }
  champs.push(courant);
  return champs;
}

function echapper(champ: string): string {
  return /[",\n]/.test(champ) ? `"${champ.replace(/"/g, '""')}"` : champ;
}

/** CSV UTF-8 séparé par des virgules, champs échappés, un saut de ligne final. */
export function versCsvSource(texte: string, separateur: SeparateurTableau): string {
  return (
    lignesDe(texte)
      .map((ligne) =>
        decouper(ligne, separateur)
          .map((champ) => echapper(champ))
          .join(","),
      )
      .join("\n") + "\n"
  );
}

function nomFichierCsv(nom: string): string {
  const net = nom.trim();
  return net.toLowerCase().endsWith(".csv") ? net : `${net}.csv`;
}

/** Même fonction de dépôt que le bouton « Ajouter » : le serveur fait les contrôles. */
export function enregistrerCollageCommeSource(
  projet: string,
  nom: string,
  texte: string,
  separateur: SeparateurTableau,
): Promise<ResultatSource> {
  if (nom.trim() === "") return Promise.reject(new Error("Donne un nom à la source."));
  const csv = versCsvSource(texte, separateur);
  return ajouterSource(projet, new File([csv], nomFichierCsv(nom), { type: "text/csv" }));
}

export interface ControleurCollage {
  coller: (texte: string) => { intercepte: boolean };
  enAttente: () => CollageEnAttente | null;
  collerQuandMeme: () => void;
  annuler: () => void;
  enregistrerCommeSource: (nom: string) => Promise<boolean>;
}

export function creerControleurCollage(rappels: {
  inserer: (texte: string) => void;
  enregistrerSource: (nomFichier: string, csv: string) => unknown;
}): ControleurCollage {
  let attente: CollageEnAttente | null = null;
  return {
    coller(texte) {
      const detection = detecterCollageTabulaire(texte);
      if (!detection) {
        rappels.inserer(texte);
        return { intercepte: false };
      }
      attente = { texte, ...detection };
      return { intercepte: true };
    },
    enAttente: () => attente,
    collerQuandMeme() {
      if (!attente) return;
      const { texte } = attente;
      attente = null;
      rappels.inserer(texte);
    },
    annuler() {
      attente = null;
    },
    async enregistrerCommeSource(nom) {
      if (!attente || nom.trim() === "") return false;
      const { texte, separateur } = attente;
      await rappels.enregistrerSource(nomFichierCsv(nom), versCsvSource(texte, separateur));
      attente = null;
      return true;
    },
  };
}
