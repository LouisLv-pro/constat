import { lireEtat, mettreAJourEtat, type Stockage } from "@/lib/etatInterface";

// Spec 49, « Mise en page selon la largeur » : tout le calcul tient ici, sans DOM. `App.tsx` lit la
// largeur de la fenêtre, appelle `calculerMiseEnPage` et applique le résultat.

export const SEUIL_LARGE = 1360;
export const SEUIL_MOYEN = 1000;
export const LARGEUR_BARRE_OUVERTE = 288;
export const LARGEUR_BARRE_ICONES = 56;
export const LARGEUR_CONVERSATION_MIN = 360;
export const LARGEUR_CONVERSATION_MOYEN_MIN = 480;
export const LARGEUR_PANNEAU_MIN = 360;
export const LARGEUR_PANNEAU_DEFAUT = 720;
export const SEUIL_SELECTEUR_SAISIE = 480;

export type PalierFenetre = "large" | "moyen" | "etroit";

/** Choix manuel de la barre (`⌘\`) : valable tant que la fenêtre reste dans le même palier. */
export interface ChoixBarre {
  palier: PalierFenetre;
  ouverte: boolean;
}

export interface EtatBarre {
  /** `fixe` (288), `icones` (56) ou `superposee` (par-dessus la conversation, hors flux). */
  mode: "fixe" | "icones" | "superposee";
  ouverte: boolean;
  largeur: number;
  largeurFlux: number;
}

export interface SeparateurPanneau {
  valuemin: number;
  valuemax: number;
  valuenow: number;
}

export interface EtatPanneau {
  /** `plein` (spec 112) : toute la fenêtre, par-dessus la barre et la conversation. */
  mode: "ferme" | "cote" | "superpose" | "plein";
  redimensionnable: boolean;
  largeur: number;
  separateur: SeparateurPanneau | null;
}

export interface MiseEnPage {
  palier: PalierFenetre;
  barre: EtatBarre;
  panneau: EtatPanneau;
  largeurConversation: number;
  selecteurSousSaisie: boolean;
}

export interface EntreeMiseEnPage {
  largeurFenetre: number;
  /** Le panneau de droite est ouvert : un support, ou un tableau de bord (spec 112). */
  supportOuvert: boolean;
  largeurSupportGardee?: number | null;
  choixBarre?: ChoixBarre | null;
  /** « Agrandir » d'un tableau de bord : le panneau couvre toute la fenêtre. */
  agrandi?: boolean;
}

export function palierFenetre(largeurFenetre: number): PalierFenetre {
  if (largeurFenetre >= SEUIL_LARGE) return "large";
  if (largeurFenetre >= SEUIL_MOYEN) return "moyen";
  return "etroit";
}

export function basculerBarreManuellement(
  barreOuverteActuelle: boolean,
  largeurFenetre: number,
): ChoixBarre {
  return { palier: palierFenetre(largeurFenetre), ouverte: !barreOuverteActuelle };
}

/** Le choix manuel est oublié dès que la fenêtre change de palier. */
export function choixBarreApresRedimensionnement(
  choix: ChoixBarre | null,
  largeurFenetre: number,
): ChoixBarre | null {
  return choix && choix.palier === palierFenetre(largeurFenetre) ? choix : null;
}

function calculerBarre(palier: PalierFenetre, choix: ChoixBarre | null): EtatBarre {
  const ouverte = choix ? choix.ouverte : palier === "large";
  if (palier === "etroit") {
    return {
      mode: "superposee",
      ouverte,
      largeur: ouverte ? LARGEUR_BARRE_OUVERTE : 0,
      largeurFlux: 0,
    };
  }
  if (ouverte) {
    return {
      mode: "fixe",
      ouverte: true,
      largeur: LARGEUR_BARRE_OUVERTE,
      largeurFlux: LARGEUR_BARRE_OUVERTE,
    };
  }
  return {
    mode: "icones",
    ouverte: false,
    largeur: LARGEUR_BARRE_ICONES,
    largeurFlux: LARGEUR_BARRE_ICONES,
  };
}

export function calculerMiseEnPage({
  largeurFenetre,
  supportOuvert,
  largeurSupportGardee,
  choixBarre,
  agrandi = false,
}: EntreeMiseEnPage): MiseEnPage {
  const palier = palierFenetre(largeurFenetre);
  const choix = choixBarreApresRedimensionnement(choixBarre ?? null, largeurFenetre);
  const barre = calculerBarre(palier, choix);
  const espace = largeurFenetre - barre.largeurFlux;

  let panneau: EtatPanneau = {
    mode: "ferme",
    redimensionnable: false,
    largeur: 0,
    separateur: null,
  };
  let largeurConversation = espace;

  if (supportOuvert && agrandi) {
    panneau = {
      mode: "plein",
      redimensionnable: false,
      largeur: largeurFenetre,
      separateur: null,
    };
  } else if (supportOuvert) {
    const planchers =
      palier === "large" ? LARGEUR_CONVERSATION_MIN : LARGEUR_CONVERSATION_MOYEN_MIN;
    const maximum = espace - planchers;
    if (palier === "etroit" || maximum < LARGEUR_PANNEAU_MIN) {
      // Par-dessus la conversation, qui garde sa largeur.
      panneau = { mode: "superpose", redimensionnable: false, largeur: espace, separateur: null };
    } else {
      const gardee =
        typeof largeurSupportGardee === "number" &&
        Number.isFinite(largeurSupportGardee) &&
        largeurSupportGardee > 0
          ? largeurSupportGardee
          : LARGEUR_PANNEAU_DEFAUT;
      const largeur = Math.min(Math.max(gardee, LARGEUR_PANNEAU_MIN), maximum);
      panneau = {
        mode: "cote",
        redimensionnable: true,
        largeur,
        separateur: { valuemin: LARGEUR_PANNEAU_MIN, valuemax: maximum, valuenow: largeur },
      };
      largeurConversation = espace - largeur;
    }
  }

  return {
    palier,
    barre,
    panneau,
    largeurConversation,
    selecteurSousSaisie: largeurConversation < SEUIL_SELECTEUR_SAISIE,
  };
}

export function largeurSupportInitiale(stockage: Stockage): number {
  return lireEtat(stockage).largeurSupport ?? LARGEUR_PANNEAU_DEFAUT;
}

export function enregistrerLargeurSupport(stockage: Stockage, largeur: number): void {
  mettreAJourEtat(stockage, (etat) => ({ ...etat, largeurSupport: largeur }));
}
