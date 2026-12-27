import { useCallback, useEffect, useMemo, useState } from "react";
import {
  archiver as archiverFil,
  chercher,
  definirEtatFil,
  epingler as epinglerFil,
  listerConversations,
  listerEpinglees,
  renommer as renommerFil,
  retitrerDepuisSupport,
  supprimerConversation,
  type Conversation,
  type ResultatRecherche,
} from "@/lib/conversations";
import { messageErreur } from "@/lib/ui";
import {
  appliquerArchivage,
  creerAnnulationArchivage,
  etatToursInitial,
  fusionnerPages,
  fusionnerRelecture,
  marquerEnCours,
  marquerTermine,
  type BandeauArchivage,
  type EtatTours,
} from "./liste";

interface Liste {
  projet: string;
  /** Les pages lues, sans trou : leur nombre dit où commence la suivante. */
  conversations: Conversation[];
  aPlus: boolean;
  /** Toutes les épinglées, lues à part : certaines sont au-delà des pages lues. */
  epinglees: Conversation[];
}

/** Applique le même changement aux pages et aux épinglées. */
function changer(
  liste: Liste | null,
  changement: (conversations: Conversation[]) => Conversation[],
): Liste | null {
  return (
    liste && {
      ...liste,
      conversations: changement(liste.conversations),
      epinglees: changement(liste.epinglees),
    }
  );
}

export type EtatRecherche =
  | { requete: string; etat: "chargement" }
  | { requete: string; etat: "pret"; resultats: ResultatRecherche[] }
  | { requete: string; etat: "erreur"; message: string };

/** Délai entre deux relectures tant qu'un fil a un tour en cours (pastille de la liste). */
const RELECTURE_TOURS_MS = 5000;

/** Les conversations du projet ouvert, lues sur le serveur (fils filtrés par projet). */
export function useConversations(projet: string | null, filAffiche: string | null = null) {
  const [liste, setListe] = useState<Liste | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [recherche, setRecherche] = useState<EtatRecherche | null>(null);
  const [enCoursLocal, setEnCoursLocal] = useState<readonly string[]>([]);
  const [bandeau, setBandeau] = useState<BandeauArchivage | null>(null);
  // Incrémenté pour relire la liste (nouvelle conversation, suppression).
  const [relecture, setRelecture] = useState(0);

  useEffect(() => {
    if (!projet) return;
    let annule = false;
    Promise.all([listerConversations(projet), listerEpinglees(projet)])
      .then(([page, epinglees]) => {
        if (annule) return;
        // Relecture du même projet : les pages déjà chargées (« Voir plus ») ne sont pas écrasées.
        setListe((courante) => {
          if (!courante || courante.projet !== projet) return { projet, ...page, epinglees };
          const fusion = fusionnerRelecture(courante.conversations, page, courante.aPlus);
          return { projet, ...fusion, epinglees };
        });
        setErreur(null);
      })
      .catch((e: unknown) => {
        if (!annule) setErreur(messageErreur(e));
      });
    return () => {
      annule = true;
    };
  }, [projet, relecture]);

  // Un autre projet : ni recherche ni bandeau du précédent.
  useEffect(() => {
    setRecherche(null);
  }, [projet]);

  // Une liste lue pour un autre projet n'est jamais montrée.
  const conversations = useMemo(
    () =>
      liste && liste.projet === projet ? fusionnerPages(liste.conversations, liste.epinglees) : [],
    [liste, projet],
  );
  const lues = liste?.conversations.length ?? 0;
  const aPlus = liste !== null && liste.projet === projet && liste.aPlus;

  // Un tour en cours sur un fil : on relit la liste pour voir la pastille tomber à sa fin.
  const aDesToursEnCours = conversations.some((c) => c.enCours === true);
  // Rien n'est relu quand la fenêtre est cachée ; elle relit en redevenant visible.
  useEffect(() => {
    if (!aDesToursEnCours) return;
    const minuteur = window.setInterval(() => {
      if (!document.hidden) setRelecture((n) => n + 1);
    }, RELECTURE_TOURS_MS);
    const auRetour = () => {
      if (!document.hidden) setRelecture((n) => n + 1);
    };
    document.addEventListener("visibilitychange", auRetour);
    return () => {
      window.clearInterval(minuteur);
      document.removeEventListener("visibilitychange", auRetour);
    };
  }, [aDesToursEnCours]);

  const rafraichir = useCallback(() => setRelecture((n) => n + 1), []);

  const modifier = useCallback((id: string, changement: Partial<Conversation>) => {
    setListe((courante) =>
      changer(courante, (conversations) =>
        conversations.map((c) => (c.id === id ? { ...c, ...changement } : c)),
      ),
    );
  }, []);

  /** Rend vrai quand le fil est supprimé ; sinon l'erreur est affichée dans la liste. */
  const supprimer = useCallback(async (id: string): Promise<boolean> => {
    try {
      await supprimerConversation(id);
      setListe((courante) =>
        changer(courante, (conversations) => conversations.filter((c) => c.id !== id)),
      );
      setErreur(null);
      return true;
    } catch (e) {
      setErreur(messageErreur(e));
      return false;
    }
  }, []);

  /** Rend vrai quand le titre est enregistré ; sinon l'erreur est affichée. */
  const renommer = useCallback(
    async (id: string, titre: string): Promise<boolean> => {
      try {
        await renommerFil(id, titre);
        modifier(id, { titre: titre.replace(/\s+/g, " ").trim(), titreSaisi: true });
        setErreur(null);
        return true;
      } catch (e) {
        setErreur(messageErreur(e));
        return false;
      }
    },
    [modifier],
  );

  const epingler = useCallback(
    async (id: string, epingle: boolean) => {
      try {
        await epinglerFil(id, epingle);
        modifier(id, { epingle });
        setErreur(null);
      } catch (e) {
        setErreur(messageErreur(e));
      }
    },
    [modifier],
  );

  /** Spec 70 : épingle et clé d'ordre écrites ensemble (glisser au-dessus du filet, Monter…). */
  const classer = useCallback(
    async (id: string, etat: { epingle?: boolean; ordre?: string }): Promise<boolean> => {
      try {
        await definirEtatFil(id, etat);
        modifier(id, etat);
        setErreur(null);
        return true;
      } catch (e) {
        setErreur(messageErreur(e));
        return false;
      }
    },
    [modifier],
  );

  // Archivage avec « Annuler » pendant 5 secondes : le contrôleur est créé une fois.
  const [archivage] = useState(() => {
    const controleur = creerAnnulationArchivage({
      archiver: async (id, archive) => {
        await archiverFil(id, archive);
        setListe((courante) =>
          changer(courante, (conversations) => appliquerArchivage(conversations, id, archive)),
        );
      },
      surChangement: () => setBandeau(controleur.bandeau()),
    });
    return controleur;
  });
  useEffect(() => () => archivage.fermer(), [archivage]);

  const archiver = useCallback(
    /** Rend vrai quand le fil est archivé. */
    async (conversation: Pick<Conversation, "id" | "titre">): Promise<boolean> => {
      try {
        await archivage.archiver(conversation);
        setErreur(null);
        return true;
      } catch (e) {
        setErreur(messageErreur(e));
        return false;
      }
    },
    [archivage],
  );
  const annulerArchivage = useCallback(async () => {
    try {
      await archivage.annuler();
    } catch (e) {
      setErreur(messageErreur(e));
    }
  }, [archivage]);
  /** Désarchive depuis le filtre « Archivées » (sans bandeau). */
  const desarchiver = useCallback(
    async (id: string) => {
      try {
        await archiverFil(id, false);
        modifier(id, { archive: false });
        setErreur(null);
      } catch (e) {
        setErreur(messageErreur(e));
      }
    },
    [modifier],
  );

  const voirPlus = useCallback(async () => {
    if (!projet) return;
    try {
      const page = await listerConversations(projet, { offset: lues });
      setListe((courante) =>
        courante && courante.projet === projet
          ? {
              ...courante,
              conversations: fusionnerPages(courante.conversations, page.conversations),
              aPlus: page.aPlus,
            }
          : courante,
      );
      setErreur(null);
    } catch (e) {
      setErreur(messageErreur(e));
    }
  }, [projet, lues]);

  /** Un support vient d'être composé dans ce fil : il prend son titre, sauf titre saisi. */
  const retitrer = useCallback(
    async (id: string, titreSupport: string) => {
      const connue = conversations.find((c) => c.id === id);
      try {
        const modifie = await retitrerDepuisSupport(
          { id, titreSaisi: connue?.titreSaisi ?? false },
          titreSupport,
        );
        if (modifie) setRelecture((n) => n + 1);
      } catch {
        // Titre non mis à jour : il reste le premier message.
      }
    },
    [conversations],
  );

  const lancerRecherche = useCallback(
    async (requete: string) => {
      if (!projet) return;
      setRecherche({ requete, etat: "chargement" });
      try {
        const resultats = await chercher(projet, requete);
        setRecherche((courante) =>
          courante?.requete === requete ? { requete, etat: "pret", resultats } : courante,
        );
      } catch (e) {
        setRecherche((courante) =>
          courante?.requete === requete
            ? { requete, etat: "erreur", message: messageErreur(e) }
            : courante,
        );
      }
    },
    [projet],
  );
  const fermerRecherche = useCallback(() => setRecherche(null), []);

  /** Le tour d'un fil commence ou finit : la pastille suit, même quand un autre fil est affiché. */
  const signalerTour = useCallback((id: string, enCours: boolean) => {
    setEnCoursLocal((courants) => {
      const etat: EtatTours = { ...etatToursInitial(), enCours: courants };
      return (enCours ? marquerEnCours(etat, id) : marquerTermine(etat, id)).enCours;
    });
    // Fin de tour (ou fil quitté) : les statuts sont relus sur le serveur.
    if (!enCours) setRelecture((n) => n + 1);
  }, []);
  const tours = useMemo<EtatTours>(
    () => ({ filAffiche, enCours: enCoursLocal }),
    [filAffiche, enCoursLocal],
  );

  return {
    conversations,
    aPlus,
    erreur,
    bandeau,
    recherche,
    tours,
    rafraichir,
    supprimer,
    renommer,
    epingler,
    classer,
    archiver,
    desarchiver,
    annulerArchivage,
    voirPlus,
    retitrer,
    lancerRecherche,
    fermerRecherche,
    signalerTour,
  };
}
