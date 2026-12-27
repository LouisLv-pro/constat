// Spec 09, « Défilement à trois modes » : machine d'état pure.
//
// - suivre : la vue reste en bas tant que l'utilisateur y est ;
// - ancrer : à l'envoi, le message de l'utilisateur vient en haut, la réponse se déroule dessous ;
// - libre : l'utilisateur est remonté, plus aucun défilement automatique.

export type ModeDefilement = "suivre" | "ancrer" | "libre";
export type EvenementDefilement = "envoi" | "remonte" | "aller-en-bas";

const MARGE_BAS_PX = 48;

export function modeSuivant(_mode: ModeDefilement, evenement: EvenementDefilement): ModeDefilement {
  if (evenement === "envoi") return "ancrer";
  if (evenement === "remonte") return "libre";
  return "suivre";
}

export function actionAuMorceau(mode: ModeDefilement): "bas" | "rien" {
  return mode === "suivre" ? "bas" : "rien";
}

export function actionALEnvoi(mode: ModeDefilement): "message-en-haut" | "rien" {
  return mode === "ancrer" ? "message-en-haut" : "rien";
}

export function boutonAllerEnBas(mode: ModeDefilement): boolean {
  return mode === "libre";
}

export function estEnBas(mesure: {
  scrollTop: number;
  scrollHeight: number;
  clientHeight: number;
}): boolean {
  return mesure.scrollHeight - mesure.scrollTop - mesure.clientHeight < MARGE_BAS_PX;
}

// Marge au-dessus du message ancré, plus la marge basse de la liste.
const MARGES_ANCRAGE_PX = 32;

/**
 * Spec 63 : hauteur de l'espace sous le dernier tour, juste assez pour garder le message ancré
 * en haut de la vue. Il rétrécit quand la réponse grandit et vaut zéro dès que le tour remplit
 * la vue : la fin d'un tour ne change donc pas la hauteur de la page.
 */
export function espaceAncrage(mesure: {
  hauteurVue: number;
  hautAncre: number;
  finContenu: number;
}): number {
  const tour = mesure.finContenu - mesure.hautAncre;
  return Math.max(0, mesure.hauteurVue - tour - MARGES_ANCRAGE_PX);
}

/** Un geste vers le haut : `scrollTop` a diminué. Un morceau qui allonge la page ne le fait pas. */
export function aRemonte(avant: number, apres: number): boolean {
  return apres < avant;
}
