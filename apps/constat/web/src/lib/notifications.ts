import { affichageErreur, type ClasseErreur } from "@/features/chat/erreurs";

// Spec 49, « Notifications » : quand la fenêtre n'a pas le focus et qu'un tour se termine, une
// notification le dit. Logique pure : l'API du navigateur arrive par un adaptateur, ce qui permet
// de tester sans `Notification` et de brancher les notifications système sous Tauri (spec 12).
// Une notification ne porte jamais de chiffre ni d'extrait de réponse.

export const TITRE_FENETRE_BASE = "constat";

export type PermissionNotification = "default" | "granted" | "denied";

export type EvenementFinTour =
  | { type: "support"; titre: string }
  | { type: "validation" }
  | { type: "erreur"; classe: ClasseErreur }
  | { type: "reponse" };

export interface NotificationEmise {
  titre: string;
  corps: string;
  onClick?: () => void;
}

export interface AdaptateurNotification {
  permission: () => PermissionNotification;
  demanderPermission: () => Promise<PermissionNotification>;
  emettre: (notification: NotificationEmise) => void;
}

export interface ContexteNotification {
  actif: boolean;
  fenetreActive: boolean;
  filId?: string | null;
  onFocusFenetre?: () => void;
  onOuvrirFil?: (filId: string) => void;
}

export function texteNotification(evenement: EvenementFinTour): string {
  switch (evenement.type) {
    case "support":
      return `Support prêt : ${evenement.titre}`;
    case "validation":
      return "Validation requise";
    case "erreur":
      // Seule la phrase fixe de la classe : le message brut de l'erreur peut contenir une clé.
      return `Erreur : ${
        affichageErreur({
          classe: evenement.classe,
          message: "",
          reessayable: false,
          remise_a: null,
        }).phrase
      }`;
    case "reponse":
      return "Réponse prête";
  }
}

/**
 * Appelée quand l'utilisateur choisit « Notifier » : seul moment où la permission est demandée.
 * Sans API (`adaptateur` nul) ou avec « Ne pas notifier », rien n'est demandé.
 */
export async function choisirReglageNotifications(
  actif: boolean,
  adaptateur: AdaptateurNotification | null,
): Promise<PermissionNotification | null> {
  if (!actif || adaptateur === null) return null;
  const permission = adaptateur.permission();
  return permission === "default" ? adaptateur.demanderPermission() : permission;
}

/** Émet seulement si le réglage est actif, la fenêtre sans focus et la permission accordée. */
export function notifierFinTour(
  evenement: EvenementFinTour,
  contexte: ContexteNotification,
  adaptateur: AdaptateurNotification | null,
): boolean {
  if (!contexte.actif || contexte.fenetreActive) return false;
  if (adaptateur === null || adaptateur.permission() !== "granted") return false;
  const { filId, onFocusFenetre, onOuvrirFil } = contexte;
  adaptateur.emettre({
    titre: TITRE_FENETRE_BASE,
    corps: texteNotification(evenement),
    onClick: () => {
      onFocusFenetre?.();
      if (filId) onOuvrirFil?.(filId);
    },
  });
  return true;
}

export type EtatTitreFenetre = "repos" | "en_cours" | "termine_non_vu";
export type ActionTitreFenetre = "debut_tour" | "fin_tour" | "focus";

export function titreFenetre(etat: EtatTitreFenetre): string {
  if (etat === "en_cours") return `● ${TITRE_FENETRE_BASE}`;
  if (etat === "termine_non_vu") return `✓ ${TITRE_FENETRE_BASE}`;
  return TITRE_FENETRE_BASE;
}

export function etatTitreSuivant(
  etat: EtatTitreFenetre,
  action: ActionTitreFenetre,
  fenetreActive = false,
): EtatTitreFenetre {
  if (action === "debut_tour") return "en_cours";
  if (action === "focus") return etat === "termine_non_vu" ? "repos" : etat;
  // fin_tour : seul un tour en cours se termine ; vu s'il a le focus, sinon non vu.
  if (etat === "en_cours") return fenetreActive ? "repos" : "termine_non_vu";
  return etat;
}

/** Adaptateur de l'API `Notification` du navigateur ; nul quand elle n'existe pas. */
export function adaptateurNavigateur(): AdaptateurNotification | null {
  if (typeof Notification === "undefined") return null;
  return {
    permission: () => Notification.permission,
    demanderPermission: () => Notification.requestPermission(),
    emettre: ({ titre, corps, onClick }) => {
      const notification = new Notification(titre, { body: corps });
      notification.onclick = () => {
        onClick?.();
        notification.close();
      };
    },
  };
}
