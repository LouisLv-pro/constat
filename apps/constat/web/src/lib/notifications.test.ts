import { describe, expect, it, vi } from "vitest";
import { affichageErreur, CLASSES_ERREUR, type ClasseErreur } from "@/features/chat/erreurs";
import * as etatInterface from "@/lib/etatInterface";

// Spec 49, « Notifications » :
// - quand la fenêtre n'a pas le focus et qu'un tour se termine :
//   - support publié : « Support prêt : <titre> » ;
//   - validation requise (`memoriser`) : « Validation requise » ;
//   - erreur (classe de la spec 09) : « Erreur : <phrase de la classe> » ;
//   - réponse terminée sans support : « Réponse prête » ;
// - réglage sur le poste (rubrique Apparence, spec 48), dans `etatInterface` (`notifications`,
//   défaut `false` = « Ne pas notifier », `true` = « Notifier ») ;
// - la permission du navigateur n'est demandée qu'au moment où l'utilisateur choisit « Notifier » ;
// - le texte ne porte ni chiffre ni extrait de réponse : le titre du support seulement ;
// - le titre de la fenêtre porte l'état en tête (« ● constat » pendant un tour, « ✓ constat »
//   quand un tour est fini et non vu), remis à zéro au retour du focus ;
// - un clic sur la notification ramène la fenêtre sur le fil concerné.
//
// Forme fixée par ces tests (module pur `lib/notifications.ts`) :
// - `TITRE_FENETRE_BASE` : `"constat"` ;
// - `EvenementFinTour` :
//   `{ type: "support"; titre: string }`
//   | `{ type: "validation" }`
//   | `{ type: "erreur"; classe: ClasseErreur }`
//   | `{ type: "reponse" }` ;
// - `texteNotification(evenement)` -> `string` ;
// - `choisirReglageNotifications(actif, adaptateur)` -> `Promise<PermissionNotification | null>` :
//   ne demande la permission que lorsque `actif` vaut `true` et `permission()` vaut `"default"` ;
// - `notifierFinTour(evenement, contexte, adaptateur)` -> `boolean` : émet seulement si `actif`,
//   `!fenetreActive`, `adaptateur !== null` et `permission() === "granted"` ; branche `onClick`
//   pour ramener le focus et ouvrir le fil ;
// - `titreFenetre(etat)` et `etatTitreSuivant(etat, action, fenetreActive?)` ;
// - `etatInterface.ts` : `EtatInterface` gagne `notifications: boolean` (défaut `false`).
// Chargé à l'exécution : tant que le module manque, chaque test échoue, pas la compilation.

type PermissionNotification = "default" | "granted" | "denied";

type EvenementFinTour =
  | { type: "support"; titre: string }
  | { type: "validation" }
  | { type: "erreur"; classe: ClasseErreur }
  | { type: "reponse" };

interface NotificationEmise {
  titre: string;
  corps: string;
  onClick?: () => void;
}

interface AdaptateurNotification {
  permission: () => PermissionNotification;
  demanderPermission: () => Promise<PermissionNotification>;
  emettre: (notification: NotificationEmise) => void;
}

interface ContexteNotification {
  actif: boolean;
  fenetreActive: boolean;
  filId?: string | null;
  onFocusFenetre?: () => void;
  onOuvrirFil?: (filId: string) => void;
}

type EtatTitreFenetre = "repos" | "en_cours" | "termine_non_vu";
type ActionTitreFenetre = "debut_tour" | "fin_tour" | "focus";

interface ModuleNotifications {
  TITRE_FENETRE_BASE: string;
  texteNotification: (evenement: EvenementFinTour) => string;
  choisirReglageNotifications: (
    actif: boolean,
    adaptateur: AdaptateurNotification | null,
  ) => Promise<PermissionNotification | null>;
  notifierFinTour: (
    evenement: EvenementFinTour,
    contexte: ContexteNotification,
    adaptateur: AdaptateurNotification | null,
  ) => boolean;
  titreFenetre: (etat: EtatTitreFenetre) => string;
  etatTitreSuivant: (
    etat: EtatTitreFenetre,
    action: ActionTitreFenetre,
    fenetreActive?: boolean,
  ) => EtatTitreFenetre;
}

interface EtatAvecNotifications extends etatInterface.EtatInterface {
  notifications: boolean;
}

const CHEMIN = "./notifications";

async function charger(): Promise<ModuleNotifications> {
  return (await import(/* @vite-ignore */ CHEMIN)) as ModuleNotifications;
}

function fauxAdaptateur(permissionInitiale: PermissionNotification = "granted") {
  let courante = permissionInitiale;
  const emises: NotificationEmise[] = [];
  const demanderPermission = vi.fn(async () => {
    courante = "granted";
    return courante;
  });
  const emettre = vi.fn((notification: NotificationEmise) => {
    emises.push(notification);
  });
  const adaptateur: AdaptateurNotification = {
    permission: () => courante,
    demanderPermission,
    emettre,
  };
  return { adaptateur, emises, demanderPermission, emettre };
}

function fauxStockage(
  initial: Record<string, string> = {},
): etatInterface.Stockage & { contenu: Map<string, string> } {
  const contenu = new Map(Object.entries(initial));
  return {
    contenu,
    get length() {
      return contenu.size;
    },
    key: (index) => [...contenu.keys()][index] ?? null,
    getItem: (cle) => contenu.get(cle) ?? null,
    setItem: (cle, valeur) => void contenu.set(cle, valeur),
    removeItem: (cle) => void contenu.delete(cle),
  };
}

describe("textes des notifications (quatre événements, sans chiffre ni extrait)", () => {
  // Bug attrapé : le libellé d'un des quatre événements ne suit pas le tableau de la spec, ou
  // n'utilise pas la phrase fixe de la classe d'erreur de la spec 09.
  it("produit le texte exact pour support, validation, réponse et chaque classe d'erreur", async () => {
    const { texteNotification } = await charger();

    expect(texteNotification({ type: "support", titre: "Bilan des ventes" })).toBe(
      "Support prêt : Bilan des ventes",
    );
    expect(texteNotification({ type: "validation" })).toBe("Validation requise");
    expect(texteNotification({ type: "reponse" })).toBe("Réponse prête");

    for (const classe of CLASSES_ERREUR) {
      const attendu = `Erreur : ${
        affichageErreur({
          classe,
          message: "secret 42 sk-test-1234",
          reessayable: false,
          remise_a: null,
        }).phrase
      }`;
      const rendu = texteNotification({ type: "erreur", classe });

      expect(rendu).toBe(attendu);
      expect(rendu).not.toContain("sk-test-1234");
    }
  });
});

describe("émission de notification, focus, permission et clic", () => {
  // Bug attrapé : la notification ne part pas quand la fenêtre est en arrière-plan, ou inclut
  // des chiffres (nombre de diapositives, version, extrait), ou part quand la fenêtre a le focus.
  it("sans focus et réglage sur « Notifier », émet pour le support sans chiffre ; avec focus, n'émet rien", async () => {
    const { notifierFinTour } = await charger();
    const { adaptateur, emises, demanderPermission } = fauxAdaptateur("granted");

    // Fenêtre sans focus -> émission avec le titre du support seulement, sans chiffre.
    const emis = notifierFinTour(
      { type: "support", titre: "Bilan des ventes" },
      { actif: true, fenetreActive: false, filId: "fil-42" },
      adaptateur,
    );

    expect(emis).toBe(true);
    expect(emises).toHaveLength(1);
    expect(emises[0]?.corps).toBe("Support prêt : Bilan des ventes");
    expect(emises[0]?.corps).not.toMatch(/\d/);
    expect(demanderPermission).not.toHaveBeenCalled();

    // Fenêtre avec le focus -> aucune notification.
    const emisAvecFocus = notifierFinTour(
      { type: "support", titre: "Bilan des ventes" },
      { actif: true, fenetreActive: true, filId: "fil-42" },
      adaptateur,
    );

    expect(emisAvecFocus).toBe(false);
    expect(emises).toHaveLength(1);
  });

  // Bug attrapé : avec « Ne pas notifier » (défaut), le code demande quand même la permission du
  // navigateur au chargement ou en fin de tour, ou émet une notification.
  it("avec « Ne pas notifier », aucune permission n'est demandée et rien n'est émis", async () => {
    const { choisirReglageNotifications, notifierFinTour } = await charger();
    const { adaptateur, emises, demanderPermission } = fauxAdaptateur("default");

    await choisirReglageNotifications(false, adaptateur);
    const emis = notifierFinTour(
      { type: "reponse" },
      { actif: false, fenetreActive: false, filId: "fil-1" },
      adaptateur,
    );

    expect(emis).toBe(false);
    expect(demanderPermission).not.toHaveBeenCalled();
    expect(emises).toEqual([]);
  });

  // Bug attrapé : la permission est demandée à la fin du tour au lieu du choix « Notifier », ou
  // redemandée alors qu'elle est déjà accordée ou refusée.
  it("ne demande la permission qu'au moment où l'utilisateur choisit « Notifier »", async () => {
    const { choisirReglageNotifications, notifierFinTour } = await charger();
    const { adaptateur, emises, demanderPermission } = fauxAdaptateur("default");

    // Même avec `actif: true`, si la permission n'a pas encore été accordée, une fin de tour ne
    // la demande jamais et n'émet rien.
    expect(
      notifierFinTour({ type: "validation" }, { actif: true, fenetreActive: false }, adaptateur),
    ).toBe(false);
    expect(demanderPermission).not.toHaveBeenCalled();
    expect(emises).toEqual([]);

    // L'utilisateur choisit « Notifier » -> la permission est demandée une fois.
    const resultat = await choisirReglageNotifications(true, adaptateur);
    expect(resultat).toBe("granted");
    expect(demanderPermission).toHaveBeenCalledTimes(1);

    // Un second choix alors que la permission est déjà accordée ne redemande rien.
    await choisirReglageNotifications(true, adaptateur);
    expect(demanderPermission).toHaveBeenCalledTimes(1);
  });

  // Bug attrapé : le clic sur la notification n'ouvre pas le fil concerné ni ne ramène la fenêtre.
  it("un clic sur la notification ramène la fenêtre sur le fil concerné", async () => {
    const { notifierFinTour } = await charger();
    const { adaptateur, emises } = fauxAdaptateur("granted");
    const onFocusFenetre = vi.fn();
    const onOuvrirFil = vi.fn();

    notifierFinTour(
      { type: "reponse" },
      {
        actif: true,
        fenetreActive: false,
        filId: "fil-ventes-q1",
        onFocusFenetre,
        onOuvrirFil,
      },
      adaptateur,
    );

    expect(emises).toHaveLength(1);
    emises[0]?.onClick?.();

    expect(onFocusFenetre).toHaveBeenCalledTimes(1);
    expect(onOuvrirFil).toHaveBeenCalledWith("fil-ventes-q1");
  });

  // Cas « ne sait pas » : navigateur sans API `Notification`.
  // Bug attrapé : `Notification` absent fait lever une `ReferenceError` en fin de tour.
  it("ne lève pas et n'émet rien si aucun adaptateur de notification n'est disponible", async () => {
    const { choisirReglageNotifications, notifierFinTour } = await charger();

    await expect(choisirReglageNotifications(true, null)).resolves.toBeNull();
    expect(notifierFinTour({ type: "reponse" }, { actif: true, fenetreActive: false }, null)).toBe(
      false,
    );
  });
});

describe("persistance du réglage notifications dans etatInterface", () => {
  // Bug attrapé : le réglage est activé par défaut (alors que « Ne pas notifier » est le défaut),
  // n'est pas gardé dans `constat:interface:v1`, ou accepte une valeur corrompue.
  it("défaut à false (« Ne pas notifier »), aller-retour et valeur invalide ignorée", () => {
    const stockage = fauxStockage();

    const defaut = etatInterface.lireEtat(stockage) as unknown as Partial<EtatAvecNotifications>;
    expect(defaut.notifications).toBe(false);

    const actif = {
      ...etatInterface.lireEtat(stockage),
      notifications: true,
    } as EtatAvecNotifications;
    etatInterface.ecrireEtat(stockage, actif);
    expect(
      (etatInterface.lireEtat(stockage) as unknown as Partial<EtatAvecNotifications>).notifications,
    ).toBe(true);

    const corrompu = fauxStockage({
      [etatInterface.CLE_ETAT]: JSON.stringify({ version: 1, notifications: "toujours" }),
    });
    expect(
      (etatInterface.lireEtat(corrompu) as unknown as Partial<EtatAvecNotifications>).notifications,
    ).toBe(false);
  });
});

describe("titre de la fenêtre (pendant un tour, après un tour, retour du focus)", () => {
  // Bug attrapé : le titre ne montre pas « ● constat » pendant un tour, ou ne passe pas à
  // « ✓ constat » à la fin d'un tour hors focus, ou ne se remet pas à « constat » au focus.
  it("affiche « ● constat » pendant un tour, « ✓ constat » après un tour hors focus, puis « constat » au focus", async () => {
    const { TITRE_FENETRE_BASE, titreFenetre, etatTitreSuivant } = await charger();

    expect(TITRE_FENETRE_BASE).toBe("constat");
    let etat: EtatTitreFenetre = "repos";
    expect(titreFenetre(etat)).toBe("constat");

    etat = etatTitreSuivant(etat, "debut_tour");
    expect(titreFenetre(etat)).toBe("● constat");

    etat = etatTitreSuivant(etat, "fin_tour", false);
    expect(titreFenetre(etat)).toBe("✓ constat");

    etat = etatTitreSuivant(etat, "focus");
    expect(titreFenetre(etat)).toBe("constat");
  });

  // Bug attrapé : un tour fini alors que la fenêtre a déjà le focus affiche quand même « ✓ constat »,
  // ou le retour du focus pendant un tour efface « ● constat ».
  it("n'affiche pas « ✓ » si le tour finit avec le focus, et garde « ● » si le focus revient en cours de tour", async () => {
    const { titreFenetre, etatTitreSuivant } = await charger();

    const enCours = etatTitreSuivant("repos", "debut_tour");
    expect(titreFenetre(etatTitreSuivant(enCours, "focus"))).toBe("● constat");
    expect(titreFenetre(etatTitreSuivant(enCours, "fin_tour", true))).toBe("constat");

    // Un nouveau tour alors que le précédent n'était pas encore vu repasse en « ● constat ».
    const nonVu = etatTitreSuivant(enCours, "fin_tour", false);
    expect(titreFenetre(etatTitreSuivant(nonVu, "debut_tour"))).toBe("● constat");

    // Fin de tour au repos : reste « constat ».
    expect(titreFenetre(etatTitreSuivant("repos", "fin_tour", false))).toBe("constat");
  });
});
