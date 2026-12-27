import { useCallback, useEffect, useState } from "react";
import { listerModeles, listerProjets, type ListeModeles } from "@/lib/projets";
import { modeleDuFil, type ChoixLocalModele } from "./modeleFil";

export interface ChangementModeleFil {
  /** Nombre de messages déjà présents dans le fil au moment du changement. */
  apres: number;
  texte: string;
}

interface LectureModeles {
  catalogue: ListeModeles | null;
  modeleProjet: string | null;
  sensible: boolean;
}

const RIEN_LU: LectureModeles = { catalogue: null, modeleProjet: null, sensible: false };

/**
 * Spec 106 : la dernière lecture, par projet. Une conversation s'ouvre avec elle puis relit, sinon le
 * sélecteur de modèle disparaît à chaque fil ouvert et pousse ses voisins en revenant.
 */
const dernieresLectures = new Map<string, LectureModeles>();

/**
 * Lit le manifeste des modèles, le modèle du projet et l'indicateur « projet sensible »
 * (via `lister_projets`, jamais bloqué par le traçage LangSmith) et tient le choix du fil.
 */
export function useModeleConversation(
  projet: string,
  parametresOuverts: boolean,
  modeleEtat: string | null | undefined,
  humains: number,
  tourEnCours: boolean,
) {
  const [{ catalogue, modeleProjet, sensible }, setLecture] = useState(
    () => dernieresLectures.get(projet) ?? RIEN_LU,
  );
  const [modeleChoisi, setModeleChoisi] = useState<ChoixLocalModele | null>(null);
  const [changementsModele, setChangementsModele] = useState<ChangementModeleFil[]>([]);

  const rafraichir = useCallback(
    (estAnnule: () => boolean = () => false) => {
      void Promise.all([listerModeles(), listerProjets()])
        .then(([liste, projets]) => {
          if (estAnnule()) return;
          const fiche = projets.find((p) => p.id === projet);
          const lecture = {
            catalogue: liste,
            modeleProjet: fiche?.modele ?? null,
            sensible: fiche?.sensible ?? false,
          };
          dernieresLectures.set(projet, lecture);
          setLecture(lecture);
        })
        .catch(() => {
          // Serveur indisponible : on garde le dernier état lu sans bloquer la saisie.
        });
    },
    [projet],
  );

  useEffect(() => {
    if (parametresOuverts) return;
    let annule = false;
    rafraichir(() => annule);
    return () => {
      annule = true;
    };
  }, [rafraichir, parametresOuverts]);

  const modeleFil = modeleDuFil(modeleChoisi, humains, tourEnCours, modeleEtat);

  const choisirModele = useCallback(
    (id: string, ligne: string | null, nombreMessages: number, humainsAuChoix: number) => {
      setModeleChoisi({ modele: id, humains: humainsAuChoix });
      if (ligne) {
        setChangementsModele((precedents) => [
          ...precedents,
          { apres: nombreMessages, texte: ligne },
        ]);
      }
    },
    [],
  );

  return {
    catalogue,
    modeleProjet,
    sensible,
    modeleFil,
    changementsModele,
    choisirModele,
    rafraichirCatalogue: rafraichir,
  };
}
