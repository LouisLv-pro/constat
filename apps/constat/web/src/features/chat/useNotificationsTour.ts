import { useEffect, useRef } from "react";
import { etatLocal } from "@/lib/etatInterface";
import {
  adaptateurNavigateur,
  etatTitreSuivant,
  notifierFinTour,
  TITRE_FENETRE_BASE,
  titreFenetre,
  type ActionTitreFenetre,
  type EtatTitreFenetre,
  type EvenementFinTour,
} from "@/lib/notifications";
import type { ClasseErreur } from "./erreurs";
import type { Artefact } from "./types";

/**
 * Spec 49 : titre de la fenêtre (« ● constat » pendant un tour, « ✓ constat » après un tour non vu)
 * et notification en fin de tour quand la fenêtre n'a pas le focus et que le réglage est actif.
 * Ne touche ni au fil ni au flux : lit seulement ce que `Chat` sait déjà.
 */
export function useNotificationsTour({
  enCours,
  validation,
  erreur,
  artefacts,
  obtenirFil,
  onOuvrirFil,
}: {
  enCours: boolean;
  /** Le tour s'est arrêté sur une validation (`memoriser`). */
  validation: boolean;
  erreur: ClasseErreur | null;
  artefacts: Artefact[] | undefined;
  obtenirFil: () => string | null;
  onOuvrirFil?: (fil: string) => void;
}) {
  const etatTitre = useRef<EtatTitreFenetre>("repos");
  const precedent = useRef(false);
  const artefactsAuDebut = useRef(0);

  useEffect(() => {
    const appliquer = (action: ActionTitreFenetre, fenetreActive?: boolean) => {
      etatTitre.current = etatTitreSuivant(etatTitre.current, action, fenetreActive);
      document.title = titreFenetre(etatTitre.current);
    };
    const auFocus = () => appliquer("focus");
    window.addEventListener("focus", auFocus);
    return () => {
      window.removeEventListener("focus", auFocus);
      etatTitre.current = "repos";
      document.title = TITRE_FENETRE_BASE;
    };
  }, []);

  useEffect(() => {
    if (precedent.current === enCours) return;
    precedent.current = enCours;
    if (enCours) {
      artefactsAuDebut.current = artefacts?.length ?? 0;
      etatTitre.current = etatTitreSuivant(etatTitre.current, "debut_tour");
      document.title = titreFenetre(etatTitre.current);
      return;
    }
    const fenetreActive = document.hasFocus();
    etatTitre.current = etatTitreSuivant(etatTitre.current, "fin_tour", fenetreActive);
    document.title = titreFenetre(etatTitre.current);

    const nouveau = artefacts && artefacts.length > artefactsAuDebut.current;
    const dernier = nouveau ? artefacts[artefacts.length - 1] : undefined;
    let evenement: EvenementFinTour;
    if (validation) evenement = { type: "validation" };
    else if (erreur) evenement = { type: "erreur", classe: erreur };
    else if (dernier) evenement = { type: "support", titre: dernier.titre };
    else evenement = { type: "reponse" };
    notifierFinTour(
      evenement,
      {
        actif: etatLocal().notifications,
        fenetreActive,
        filId: obtenirFil(),
        onFocusFenetre: () => window.focus(),
        onOuvrirFil,
      },
      adaptateurNavigateur(),
    );
  }, [enCours, validation, erreur, artefacts, obtenirFil, onOuvrirFil]);
}
