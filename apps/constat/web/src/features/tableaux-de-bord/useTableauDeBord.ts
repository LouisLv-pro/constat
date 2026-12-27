import { useCallback, useEffect, useMemo, useState } from "react";
import {
  lireTableauDeBord,
  type ChoixFiltre,
  type ProjetOuvert,
  type TableauLu,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";

interface Choix {
  /** `null` : le premier onglet. */
  onglet: string | null;
  /** Les filtres touchés seulement : un filtre absent garde son départ. */
  filtres: Readonly<Record<string, ChoixFiltre>>;
}

const DEPART: Choix = { onglet: null, filtres: {} };

interface Lecture {
  /** La demande à laquelle elle répond. */
  demande: object | null;
  lu: TableauLu | null;
  /** Lue avec `lu`, sauf quand `lu` est une ancienne version. */
  courante: number | null;
  /** `enDepart` : la demande refusée ne portait ni onglet ni filtre, il n'y a pas où revenir. */
  echec: { texte: string; enDepart: boolean } | null;
}

/** Ce qui est gardé hors du panneau (choix, écriture en attente) l'est sous cette clé. */
export const cleTableau = (projet: string, tableau: string) => `${projet}/${tableau}`;

/**
 * Onglet et filtres de chaque tableau, tant que l'app est ouverte : fermer le panneau ne les perd
 * pas. Jamais écrits sur le poste (`localStorage`) : ce sont des valeurs des données.
 */
const choixGardes = new Map<string, Choix>();

/**
 * Ce qui change le calcul d'un tableau dans le projet ouvert : dépôt, source archivée, contrat,
 * métrique, contrôle de qualité. `null` tant que le projet n'est pas lu.
 */
export function signatureDonnees(ouvert: ProjetOuvert | null): string | null {
  if (!ouvert) return null;
  const { sources, contrats, metriques, qualite } = ouvert;
  return JSON.stringify([
    sources.map((s) => [s.table, s.depose_le, s.archive === true, s.lignes, s.colonnes]),
    contrats,
    metriques,
    qualite,
  ]);
}

interface Entree {
  projet: string;
  tableau: string;
  /** Une nouvelle version, ou une nouvelle signature des données, fait relire le tableau. */
  version: number;
  donnees: string | null;
  /** Une ancienne version à lire ; `null` : la courante. */
  ancienne: number | null;
  /** Les écritures abouties : une de plus fait relire, même si le projet n'a pas pu être relu. */
  ecrites: number;
}

const enDepart = ({ onglet, filtres }: Choix) =>
  onglet === null && Object.keys(filtres).length === 0;

/**
 * Le tableau calculé et les choix de l'utilisateur. L'ancienne lecture reste jusqu'à la nouvelle, et
 * seule la dernière demande s'affiche. À monter avec une clé (`cleTableau`) par projet et tableau.
 */
export function useTableauDeBord({ projet, tableau, version, donnees, ancienne, ecrites }: Entree) {
  const cle = cleTableau(projet, tableau);
  const [choix, setChoix] = useState(() => choixGardes.get(cle) ?? DEPART);
  useEffect(() => {
    choixGardes.set(cle, choix);
  }, [cle, choix]);

  const [essai, setEssai] = useState(0);
  // Un objet neuf par demande : comparé à celui de la lecture affichée, il dit si elle est à jour.
  const demande = useMemo(
    () => ({ projet, tableau, version, donnees, ancienne, ecrites, choix, essai }),
    [projet, tableau, version, donnees, ancienne, ecrites, choix, essai],
  );
  const [lecture, setLecture] = useState<Lecture>({
    demande: null,
    lu: null,
    courante: null,
    echec: null,
  });

  useEffect(() => {
    if (demande.donnees === null) return;
    let depassee = false;
    lireTableauDeBord(demande.projet, demande.tableau, {
      ...demande.choix,
      version: demande.ancienne,
    }).then(
      (lu) => {
        if (depassee) return;
        setLecture(({ courante }) => ({
          demande,
          lu,
          courante: demande.ancienne === null ? lu.version : courante,
          echec: null,
        }));
      },
      (e: unknown) => {
        if (depassee) return;
        const echec = { texte: messageErreur(e), enDepart: enDepart(demande.choix) };
        setLecture((avant) => ({ ...avant, demande, echec }));
      },
    );
    return () => {
      depassee = true;
    };
  }, [demande]);

  const { lu, courante, echec } = lecture;
  return {
    lu,
    /** La version courante du tableau, telle que l'agent l'a rendue ; `null` : pas encore lue. */
    courante,
    enAttente: lecture.demande !== demande,
    /**
     * L'échec de la dernière lecture finie ; `lu` porte alors le calcul d'avant. Il reste pendant la
     * relecture : le bouton qui la demande garde sa place et le focus.
     */
    echec,
    /** L'onglet choisi, sauf s'il a disparu du tableau. */
    onglet: lu?.onglets.some((o) => o.id === choix.onglet) ? choix.onglet : (lu?.onglet ?? null),
    filtres: choix.filtres,
    choisirOnglet: useCallback((onglet: string) => setChoix((c) => ({ ...c, onglet })), []),
    choisirFiltre: useCallback(
      (id: string, valeur: ChoixFiltre) =>
        setChoix((c) => ({ ...c, filtres: { ...c.filtres, [id]: valeur } })),
      [],
    ),
    reinitialiserFiltres: useCallback(
      () => setChoix((c) => ({ ...c, filtres: DEPART.filtres })),
      [],
    ),
    /** Sortie de secours : un onglet ou un filtre gardé que l'agent refuse. */
    repartirDuDepart: useCallback(() => setChoix(DEPART), []),
    relire: useCallback(() => setEssai((n) => n + 1), []),
  };
}
