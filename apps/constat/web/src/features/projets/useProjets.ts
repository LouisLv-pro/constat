import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  creerProjet,
  definirEtatProjet,
  listerProjets,
  ouvrirProjet,
  renommerProjet,
  supprimerProjet,
  type EtatLigne,
  type FicheProjet,
  type ProjetOuvert,
} from "@/lib/projets";
import { etatLocal, modifierEtatLocal } from "@/lib/etatInterface";
import { messageErreur } from "@/lib/ui";
import { useDernier } from "@/lib/useDernier";
import { projetInexistant } from "./projetInconnu";

function lireDernierProjet(): string | null {
  return etatLocal().dernierProjet;
}

function retenirProjet(id: string | null) {
  modifierEtatLocal((etat) => ({ ...etat, dernierProjet: id }));
}

/** Liste des projets, projet ouvert et son contenu, lus par le graphe `projet`. */
export function useProjets() {
  // Toutes les fiches, archivées comprises (spec 46) : `projets` n'expose que les actives.
  const [tous, setTous] = useState<FicheProjet[]>([]);
  const projets = useMemo(() => tous.filter((p) => p.archive !== true), [tous]);
  const [projetId, setProjetId] = useState<string | null>(lireDernierProjet);
  const [ouvert, setOuvert] = useState<ProjetOuvert | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const lireProjetId = useDernier(projetId);
  // Spec 96 : deux lectures peuvent finir en désordre ; la plus ancienne est alors ignorée.
  const relectures = useRef({ lancee: 0, appliquee: 0 });

  useEffect(() => {
    let annule = false;
    listerProjets({ inclureArchives: true })
      .then((liste) => {
        if (!annule) setTous(liste);
      })
      .catch((e: unknown) => {
        if (!annule) setErreur(messageErreur(e));
      });
    return () => {
      annule = true;
    };
  }, []);

  useEffect(() => {
    if (!projetId) return;
    let annule = false;
    const rang = ++relectures.current.lancee;
    ouvrirProjet(projetId)
      .then((projet) => {
        if (annule || rang < relectures.current.appliquee) return;
        relectures.current.appliquee = rang;
        setOuvert(projet);
        setErreur(null);
      })
      .catch((e: unknown) => {
        if (annule) return;
        // Projet disparu : on ne le rouvre plus. Serveur arrêté : on le garde pour le prochain démarrage.
        setErreur(messageErreur(e));
        if (projetInexistant(e)) retenirProjet(null);
        setProjetId(null);
      });
    return () => {
      annule = true;
    };
  }, [projetId]);

  const choisir = useCallback((id: string | null) => {
    retenirProjet(id);
    setErreur(null);
    setProjetId(id);
  }, []);

  const rafraichir = useCallback(async () => {
    if (!projetId) return;
    const rang = ++relectures.current.lancee;
    const projet = await ouvrirProjet(projetId);
    // Le projet a pu changer pendant la lecture (dépôt d'un fichier, puis autre projet ouvert) : la
    // sienne ne compte alors pas, celle du nouveau projet peut être encore en route.
    if (lireProjetId() !== projetId || rang < relectures.current.appliquee) return;
    relectures.current.appliquee = rang;
    setOuvert(projet);
  }, [projetId, lireProjetId]);

  /** Relit la liste : ses compteurs (spec 69) ne suivent pas ce que fait l'agent. */
  const relireListe = useCallback(async () => {
    setTous(await listerProjets({ inclureArchives: true }));
  }, []);

  /** Après une panne (« Réessayer » de l'accueil) : la liste, puis le dernier projet. */
  const reprendre = useCallback(async () => {
    try {
      await relireListe();
      setErreur(null);
      setProjetId(lireDernierProjet());
    } catch (e) {
      setErreur(messageErreur(e));
    }
  }, [relireListe]);

  /**
   * Liste un projet qui vient d'être créé, et l'ouvre. `depart` : le projet ouvert quand la création
   * est partie (`null` : l'accueil). S'il n'est plus affiché, l'utilisateur reste où il est : rend faux.
   */
  const adopter = useCallback(
    async (fiche: FicheProjet, depart?: string | null): Promise<boolean> => {
      await relireListe();
      if (depart !== undefined && lireProjetId() !== depart) return false;
      choisir(fiche.id);
      return true;
    },
    [relireListe, lireProjetId, choisir],
  );

  /** Comme `adopter`, rend faux si l'utilisateur a changé de projet pendant la création. */
  const creer = useCallback(
    async (nom: string): Promise<boolean> => {
      const depart = lireProjetId();
      return adopter(await creerProjet(nom), depart);
    },
    [lireProjetId, adopter],
  );

  /** Remplace une fiche de la liste par celle que le serveur vient de rendre. */
  // Fusion : `renommer` et `definir_etat` ne rendent pas les compteurs de `lister` (spec 69).
  const remplacer = useCallback((fiche: FicheProjet) => {
    setTous((liste) => liste.map((p) => (p.id === fiche.id ? { ...p, ...fiche } : p)));
  }, []);

  /** Rend vrai quand le nom est enregistré ; sinon l'erreur est affichée. */
  const renommer = useCallback(
    async (id: string, nom: string): Promise<boolean> => {
      try {
        remplacer(await renommerProjet(id, nom));
        if (id === projetId) setOuvert(await ouvrirProjet(id));
        setErreur(null);
        return true;
      } catch (e) {
        setErreur(messageErreur(e));
        return false;
      }
    },
    [projetId, remplacer],
  );

  const definirEtat = useCallback(
    /** Rend vrai quand l'état est enregistré ; sinon l'erreur est affichée. */
    async (id: string, etat: EtatLigne): Promise<boolean> => {
      try {
        remplacer(await definirEtatProjet(id, etat));
        setErreur(null);
        return true;
      } catch (e) {
        setErreur(messageErreur(e));
        return false;
      }
    },
    [remplacer],
  );

  /** Rend vrai quand le projet est dans la corbeille ; le projet ouvert est alors fermé. */
  const supprimer = useCallback(
    async (fiche: FicheProjet): Promise<boolean> => {
      try {
        await supprimerProjet(fiche.id, fiche.nom);
      } catch (e) {
        setErreur(messageErreur(e));
        return false;
      }
      setTous((liste) => liste.filter((p) => p.id !== fiche.id));
      // Le projet ouvert au retour du serveur : l'utilisateur a pu en changer pendant l'attente.
      if (fiche.id === lireProjetId()) {
        setOuvert(null);
        choisir(null);
      }
      setErreur(null);
      return true;
    },
    [lireProjetId, choisir],
  );

  return {
    adopter,
    tous,
    projets,
    renommer,
    definirEtat,
    supprimer,
    projetId,
    // Le contenu d'un autre projet, encore affiché pendant le chargement, n'est pas rendu.
    ouvert: ouvert && ouvert.id === projetId ? ouvert : null,
    erreur,
    choisir,
    rafraichir,
    relireListe,
    reprendre,
    creer,
  };
}
