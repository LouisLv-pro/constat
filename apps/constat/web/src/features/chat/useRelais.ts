import { useCallback, useEffect, useRef, useState } from "react";
import { creerConversationRelais } from "@/lib/conversations";
import { preparerRelais } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { poursuivreAvecRelais } from "./compaction";

export type EtatRelais =
  { etat: "repos" } | { etat: "prepare" } | { etat: "erreur"; message: string };

/**
 * Spec 54 : « Poursuivre ». Le texte du relais est écrit par le serveur sans modèle
 * (`preparer_relais`), puis le fil neuf est créé avec les métadonnées `relais` et `suite_de`.
 * Rien n'est écrit dans la saisie ni dans un message.
 */
export function useRelais({
  projet,
  obtenirFil,
  construireFil,
  titreFil,
  onOuvrir,
}: {
  projet: string;
  obtenirFil: () => string | null;
  /** État du fil quitté, lu au moment du clic (jamais gardé dans un état React). */
  construireFil: () => Record<string, unknown>;
  titreFil: () => string;
  onOuvrir: (fil: string) => void;
}) {
  const [relais, setRelais] = useState<EtatRelais>({ etat: "repos" });
  const actif = useRef(true);
  useEffect(() => {
    actif.current = true;
    return () => {
      actif.current = false;
    };
  }, []);

  const poursuivre = useCallback(async () => {
    const filQuitte = obtenirFil();
    if (!filQuitte) {
      setRelais({
        etat: "erreur",
        message: "Cette conversation n'a pas encore de fil à poursuivre.",
      });
      return;
    }
    setRelais({ etat: "prepare" });
    try {
      const texte = await preparerRelais(projet, construireFil());
      const { fil } = await poursuivreAvecRelais({
        projet,
        filQuitte,
        titreFil: titreFil(),
        relais: texte,
        creerFil: creerConversationRelais,
      });
      if (actif.current) setRelais({ etat: "repos" });
      onOuvrir(fil);
    } catch (e) {
      if (actif.current) setRelais({ etat: "erreur", message: messageErreur(e) });
    }
  }, [projet, obtenirFil, construireFil, titreFil, onOuvrir]);

  return { relais, poursuivre };
}
