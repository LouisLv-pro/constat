// Spec 49 : en dessous de 560 pixels de panneau, les actions de l'en-tête du support passent dans un
// menu « … ». Le sélecteur de version et l'insigne de confiance (spec 29) restent toujours visibles.

export const SEUIL_EN_TETE_COMPACT = 560;

/** Les actions de l'en-tête du support que le menu « … » peut recevoir. */
export type ActionEnTete =
  "exporter_html" | "exporter_pdf" | "exporter_methode" | "modifier" | "automatiser";

export interface RepartitionEnTete<T> {
  compact: boolean;
  selecteurVersionVisible: true;
  badgeConfianceVisible: true;
  enBarre: T[];
  dansMenu: T[];
  menuVisible: boolean;
}

export function repartirEnTeteSupport<T>(
  largeurPanneau: number,
  actions: readonly T[],
): RepartitionEnTete<T> {
  const compact = largeurPanneau < SEUIL_EN_TETE_COMPACT;
  return {
    compact,
    selecteurVersionVisible: true,
    badgeConfianceVisible: true,
    enBarre: compact ? [] : [...actions],
    dansMenu: compact ? [...actions] : [],
    menuVisible: compact && actions.length > 0,
  };
}
