import { useEffect, useRef, useState } from "react";
import { actualiserSources, ErreurProjet, type SourceVerifiee } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { useDernier } from "@/lib/useDernier";

interface Verification {
  projet: string;
  verifiees: SourceVerifiee[];
  erreur: string | null;
}

const AUCUNE: SourceVerifiee[] = [];

/** Une source à jour ne retire pas le compte rendu de sa dernière mise à jour, seulement une erreur. */
function fusionner(avant: SourceVerifiee[], apres: SourceVerifiee[]): SourceVerifiee[] {
  return apres.map((source) => {
    const ancienne = avant.find((a) => a.table === source.table);
    return source.etat === "a_jour" && ancienne?.etat === "actualisee" ? ancienne : source;
  });
}

/**
 * Spec 90 : fait vérifier les sources liées à l'ouverture du projet et au retour sur la fenêtre.
 * En pause (l'agent répond), la vérification demandée attend la fin de la réponse : une source ne
 * change pas entre deux requêtes d'un même tour.
 */
export function useSourcesLiees({
  projet,
  aDesLiens,
  enPause,
  onActualisees,
}: {
  projet: string | null;
  aDesLiens: boolean;
  enPause: boolean;
  /** Au moins une source a changé : le projet est à relire. */
  onActualisees: () => Promise<void>;
}) {
  const [verification, setVerification] = useState<Verification | null>(null);
  const [demande, setDemande] = useState(0);
  // Dernière demande servie : la fin d'une pause ne relance rien si rien n'a été demandé pendant.
  const servie = useRef<string | null>(null);
  const enVol = useRef<string | null>(null);
  const lireProjet = useDernier(projet);
  const lireOnActualisees = useDernier(onActualisees);

  useEffect(() => {
    if (!aDesLiens) return;
    const auRetour = () => {
      if (!document.hidden) setDemande((n) => n + 1);
    };
    window.addEventListener("focus", auRetour);
    document.addEventListener("visibilitychange", auRetour);
    return () => {
      window.removeEventListener("focus", auRetour);
      document.removeEventListener("visibilitychange", auRetour);
    };
  }, [aDesLiens]);

  useEffect(() => {
    if (!projet || !aDesLiens || enPause) return;
    const cle = `${projet}:${demande}`;
    // `focus` et `visibilitychange` arrivent ensemble : une seule vérification à la fois.
    if (servie.current === cle || enVol.current === projet) return;
    servie.current = cle;
    enVol.current = projet;
    const retenir = (verifiees: SourceVerifiee[] | null, erreur: string | null) =>
      setVerification((avant) => {
        const connues = avant?.projet === projet ? avant.verifiees : AUCUNE;
        return {
          projet,
          verifiees: verifiees ? fusionner(connues, verifiees) : connues,
          erreur,
        };
      });
    actualiserSources(projet)
      .then(async (verifiees) => {
        retenir(verifiees, null);
        if (verifiees.some((s) => s.etat === "actualisee") && lireProjet() === projet) {
          await lireOnActualisees()();
        }
      })
      .catch((e: unknown) => {
        // Serveur arrêté : le reste de l'interface le dit déjà, la prochaine vérification réessaie.
        if (!(e instanceof ErreurProjet && e.injoignable)) retenir(null, messageErreur(e));
      })
      .finally(() => {
        if (enVol.current === projet) enVol.current = null;
      });
  }, [projet, aDesLiens, enPause, demande, lireProjet, lireOnActualisees]);

  const courante = verification !== null && verification.projet === projet ? verification : null;
  return { verifiees: courante?.verifiees ?? AUCUNE, erreur: courante?.erreur ?? null };
}
