// Spec 09 : tout ce que l'interface retient sur le poste est gardé ici, sous une clé versionnée.
// Le stockage est passé en argument (un `Storage` du navigateur, ou un faux dans les tests).

export const CLE_ETAT = "constat:interface:v1";
export const MAX_RECENTS = 10;
const VERSION = 1;

/** Spec 61 : les cinq niveaux de réflexion, de `low` à `max` (« Auto » n'a pas de valeur). */
export const NIVEAUX_REFLEXION = ["low", "medium", "high", "xhigh", "max"] as const;
export type NiveauReflexion = (typeof NIVEAUX_REFLEXION)[number];

export function estNiveauReflexion(valeur: unknown): valeur is NiveauReflexion {
  return typeof valeur === "string" && (NIVEAUX_REFLEXION as readonly string[]).includes(valeur);
}

export type ThemeInterface = "clair" | "sombre" | "systeme";

export interface EtatInterface {
  largeurSupport: number | null;
  sections: Record<string, boolean>;
  dernierProjet: string | null;
  derniereRubrique: string | null;
  brouillons: Record<string, string>;
  affichageEtapes: "resumer" | "tout";
  theme: ThemeInterface;
  recents: string[];
  /** Spec 49 : notifier la fin d'un tour quand la fenêtre n'a pas le focus. */
  notifications: boolean;
  /** Spec 44 : proposer des questions de départ et des suites (défaut : oui). */
  proposerQuestions: boolean;
  /**
   * Spec 61 : dernier niveau de réflexion choisi par modèle. Absent tant qu'aucun niveau n'est
   * mémorisé.
   */
  reflexions?: Record<string, NiveauReflexion>;
}

export interface Stockage {
  readonly length: number;
  key: (index: number) => string | null;
  getItem: (cle: string) => string | null;
  setItem: (cle: string, valeur: string) => void;
  removeItem: (cle: string) => void;
}

const ANCIEN_PREFIXE_SECTION = "constat:section:";
const ANCIEN_DERNIER_PROJET = "constat:dernier-projet";
const ANCIENNE_RUBRIQUE = "constat:parametres:rubrique";

function parDefaut(): EtatInterface {
  return {
    largeurSupport: null,
    sections: {},
    dernierProjet: null,
    derniereRubrique: null,
    brouillons: {},
    affichageEtapes: "resumer",
    theme: "systeme",
    recents: [],
    notifications: false,
    proposerQuestions: true,
  };
}

function estObjet(valeur: unknown): valeur is Record<string, unknown> {
  return typeof valeur === "object" && valeur !== null && !Array.isArray(valeur);
}

function dictionnaire<T>(valeur: unknown, garde: (v: unknown) => v is T): Record<string, T> {
  if (!estObjet(valeur)) return {};
  const sortie: Record<string, T> = {};
  for (const [cle, v] of Object.entries(valeur)) if (garde(v)) sortie[cle] = v;
  return sortie;
}

const estBooleen = (v: unknown): v is boolean => typeof v === "boolean";
const estTexte = (v: unknown): v is string => typeof v === "string";
export const estTheme = (v: unknown): v is ThemeInterface =>
  v === "clair" || v === "sombre" || v === "systeme";

function lireRecents(valeur: unknown): string[] {
  if (!Array.isArray(valeur)) return [];
  const sortie: string[] = [];
  for (const item of valeur) {
    if (sortie.length >= MAX_RECENTS) break;
    if (typeof item === "string" && item.trim() !== "" && !sortie.includes(item)) {
      sortie.push(item);
    }
  }
  return sortie;
}

export function lireEtat(stockage: Stockage): EtatInterface {
  const defaut = parDefaut();
  try {
    const brut = stockage.getItem(CLE_ETAT);
    if (brut === null) return defaut;
    const valeur: unknown = JSON.parse(brut);
    if (!estObjet(valeur) || valeur.version !== VERSION) return defaut;
    const reflexions = dictionnaire(valeur.reflexions, estNiveauReflexion);
    return {
      // Absent tant qu'aucun niveau n'est mémorisé (un état neuf reste égal à `PAR_DEFAUT`).
      ...(Object.keys(reflexions).length > 0 ? { reflexions } : {}),
      largeurSupport:
        typeof valeur.largeurSupport === "number" && Number.isFinite(valeur.largeurSupport)
          ? valeur.largeurSupport
          : null,
      sections: dictionnaire(valeur.sections, estBooleen),
      dernierProjet: estTexte(valeur.dernierProjet) ? valeur.dernierProjet : null,
      derniereRubrique: estTexte(valeur.derniereRubrique) ? valeur.derniereRubrique : null,
      brouillons: dictionnaire(valeur.brouillons, estTexte),
      affichageEtapes: valeur.affichageEtapes === "tout" ? "tout" : "resumer",
      theme: estTheme(valeur.theme) ? valeur.theme : "systeme",
      recents: lireRecents(valeur.recents),
      notifications: valeur.notifications === true,
      proposerQuestions: valeur.proposerQuestions !== false,
    };
  } catch {
    return defaut;
  }
}

export function ecrireEtat(stockage: Stockage, etat: EtatInterface): void {
  try {
    stockage.setItem(CLE_ETAT, JSON.stringify({ version: VERSION, ...etat }));
  } catch {
    // Stockage plein ou indisponible : l'interface fonctionne, sans mémoire.
  }
}

/** Modifie l'état stocké : lecture, transformation, écriture. */
export function mettreAJourEtat(
  stockage: Stockage,
  transformer: (etat: EtatInterface) => EtatInterface,
): EtatInterface {
  const suivant = transformer(lireEtat(stockage));
  ecrireEtat(stockage, suivant);
  return suivant;
}

/** Reprend une fois les trois anciennes clés dans l'état, puis les retire. */
export function reprendreAnciennesCles(stockage: Stockage): void {
  try {
    const cles: string[] = [];
    for (let i = 0; i < stockage.length; i++) {
      const cle = stockage.key(i);
      if (cle !== null) cles.push(cle);
    }
    const sections = cles.filter((c) => c.startsWith(ANCIEN_PREFIXE_SECTION));
    const anciennes = [...sections, ANCIEN_DERNIER_PROJET, ANCIENNE_RUBRIQUE].filter((c) =>
      cles.includes(c),
    );
    if (anciennes.length === 0) return;

    const etat = lireEtat(stockage);
    const sectionsReprises: Record<string, boolean> = {};
    for (const cle of sections) {
      const valeur = stockage.getItem(cle);
      if (valeur === "1" || valeur === "0") {
        sectionsReprises[cle.slice(ANCIEN_PREFIXE_SECTION.length)] = valeur === "1";
      }
    }
    const projet = stockage.getItem(ANCIEN_DERNIER_PROJET);
    const rubrique = stockage.getItem(ANCIENNE_RUBRIQUE);
    ecrireEtat(stockage, {
      ...etat,
      sections: { ...sectionsReprises, ...etat.sections },
      dernierProjet: etat.dernierProjet ?? projet,
      derniereRubrique: etat.derniereRubrique ?? rubrique,
    });
    for (const cle of anciennes) stockage.removeItem(cle);
  } catch {
    // Stockage indisponible : rien à reprendre.
  }
}

let reprise = false;

function stockageLocal(): Stockage | null {
  try {
    const stockage = globalThis.localStorage;
    if (!reprise) {
      reprise = true;
      reprendreAnciennesCles(stockage);
    }
    return stockage;
  } catch {
    return null;
  }
}

/** Lit l'état du poste (localStorage), en reprenant d'abord les anciennes clés. */
export function etatLocal(): EtatInterface {
  const stockage = stockageLocal();
  return stockage ? lireEtat(stockage) : parDefaut();
}

/** Modifie l'état du poste ; sans stockage, ne fait rien. */
export function modifierEtatLocal(transformer: (etat: EtatInterface) => EtatInterface): void {
  const stockage = stockageLocal();
  if (stockage) mettreAJourEtat(stockage, transformer);
}

/** Une clé par fil ; pour « nouvelle conversation » (`threadId` nul), une clé par projet. */
export function cleBrouillon({
  threadId,
  projet,
}: {
  threadId: string | null;
  projet: string;
}): string {
  return threadId === null ? `projet:${projet}` : `fil:${threadId}`;
}

export function lireBrouillon(etat: EtatInterface, cle: string): string {
  return etat.brouillons[cle] ?? "";
}

export function ecrireBrouillon(etat: EtatInterface, cle: string, texte: string): EtatInterface {
  const brouillons = { ...etat.brouillons };
  if (texte === "") delete brouillons[cle];
  else brouillons[cle] = texte;
  return { ...etat, brouillons };
}

/** Le brouillon de `de` passe à `vers` : une conversation neuve vient de recevoir son fil. */
export function deplacerBrouillon(etat: EtatInterface, de: string, vers: string): EtatInterface {
  return ecrireBrouillon(ecrireBrouillon(etat, vers, lireBrouillon(etat, de)), de, "");
}

/** Spec 61 : dernier niveau de réflexion gardé pour un modèle, ou `null` (« Auto »). */
export function lireReflexion(etat: EtatInterface, modele: string): NiveauReflexion | null {
  return etat.reflexions?.[modele] ?? null;
}

/** Garde le niveau choisi pour un modèle ; `null` (« Auto ») retire le niveau gardé. */
export function ecrireReflexion(
  etat: EtatInterface,
  modele: string,
  niveau: NiveauReflexion | null,
): EtatInterface {
  const { reflexions: anciennes, ...reste } = etat;
  const reflexions = { ...anciennes };
  if (niveau === null) delete reflexions[modele];
  else reflexions[modele] = niveau;
  return Object.keys(reflexions).length > 0 ? { ...reste, reflexions } : reste;
}

/** Place un objet en tête des récents (dédoublonné, plafonné à MAX_RECENTS, sans muter l'état). */
export function enregistrerRecent(etat: EtatInterface, id: string): EtatInterface {
  if (id.trim() === "") return etat;
  const recents = [id, ...etat.recents.filter((existant) => existant !== id)].slice(0, MAX_RECENTS);
  return { ...etat, recents };
}
