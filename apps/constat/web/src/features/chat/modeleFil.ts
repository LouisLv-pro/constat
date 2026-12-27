/** Choix de modèle fait dans le sélecteur, daté par le nombre de messages de l'utilisateur. */
export interface ChoixLocalModele {
  modele: string;
  humains: number;
}

/**
 * Modèle du fil. Le choix local ne vaut que jusqu'au prochain envoi (et pendant le tour qui le
 * porte) : ensuite l'état du fil fait foi. Un modèle refusé par le serveur est remis à `null` dans
 * l'état (`ChoixModele` côté Python) ; sans cette règle, le front le renverrait à chaque tour.
 */
export function modeleDuFil(
  choix: ChoixLocalModele | null,
  humainsActuels: number,
  tourEnCours: boolean,
  modeleEtat: string | null | undefined,
): string | null {
  if (choix && (humainsActuels === choix.humains || tourEnCours)) return choix.modele;
  return modeleEtat ?? null;
}

/**
 * Nombre de messages à donner au sélecteur pour décider d'une confirmation : un fil rouvert dont la
 * liste n'est pas encore chargée compte comme commencé, jamais comme vide.
 */
export function messagesPourConfirmation(
  filRouvert: boolean,
  chargementEnCours: boolean,
  nombreMessages: number,
): number {
  if (filRouvert && chargementEnCours && nombreMessages === 0) return 1;
  return nombreMessages;
}
