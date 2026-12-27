import { useEffect, useRef, useState } from "react";
import { ajouterDocument, ajouterSource, estFeuilleAChoisir, prevoirDepot } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import {
  ajouterPuces,
  MAX_PIECES_PAR_MESSAGE,
  memesSources,
  pieceAbsente,
  remplacementAConfirmer,
  type PieceJointe,
  type Puce,
} from "./pieces";

interface Options {
  projet: string;
  /** Puces reprises d'une saisie déjà envoyée (spec 107) ; aucune pour la saisie elle-même. */
  initiales?: readonly Puce[];
  /** Tables et documents du projet relu ; `undefined` tant qu'il n'est pas lu. */
  sources?: readonly string[];
  documents?: readonly { id: string }[];
  /** Des fichiers viennent d'entrer dans le projet : il doit être relu. */
  onDepose?: () => void;
  /** Toutes les pièces sont dans le projet : le message peut partir. */
  onPret: (pieces: PieceJointe[]) => void;
}

/** Puces de la saisie (spec 91) : rien n'est déposé avant `preparer`. */
export function usePieces({ projet, initiales, sources, documents, onDepose, onPret }: Options) {
  // Dans la file, « Envoyer » est déjà passé : seul un remplacement affiché avant lui est voulu.
  const enFile = initiales !== undefined;
  const [puces, setPuces] = useState<Puce[]>(() =>
    (initiales ?? []).map((p) => ({ ...p, remplaceVu: p.remplace })),
  );
  // Lue par les fonctions asynchrones, à jour entre deux rendus.
  const courantes = useRef<Puce[]>(puces);
  const cle = useRef(0);
  // Pièces tout juste déposées : le projet n'est pas encore relu, elles ne sont pas « supprimées ».
  const [fraiches, setFraiches] = useState<PieceJointe[]>([]);
  const relues = fraiches.filter((p) => !pieceAbsente(p, sources, documents));
  if (relues.length > 0) setFraiches(fraiches.filter((p) => !relues.includes(p)));
  // Prévisions demandées, par puce : attendues avant de déposer.
  const previsions = useRef(new Map<number, Promise<void>>());
  // Un avis sur les puces, à part des erreurs du fil : il ne retient ni ne relance la file.
  const [avis, setAvis] = useState<string | null>(null);
  // Garde de réentrée (et son reflet à l'écran), et message qui attend le choix d'une feuille.
  const [occupe, setOccupe] = useState(false);
  const enPreparation = useRef(false);
  const feuilleAttendue = useRef(false);
  // Le dépôt est asynchrone : au retour, on appelle la version du dernier rendu.
  const pret = useRef(onPret);
  const monte = useRef(true);
  useEffect(() => {
    pret.current = onPret;
  });
  useEffect(() => {
    monte.current = true;
    return () => {
      monte.current = false;
    };
  }, []);

  function changer(suite: Puce[]) {
    courantes.current = suite;
    setPuces(suite);
  }
  function modifier(visee: number, champs: Partial<Puce>) {
    changer(courantes.current.map((p) => (p.cle === visee ? { ...p, ...champs } : p)));
  }

  function prevoir(visee: number, nomFichier: string, feuille?: string) {
    const demande = prevoirDepot(projet, nomFichier, feuille)
      .then((p) =>
        modifier(visee, {
          destination: p.destination,
          table: p.table,
          remplace: p.remplace ? p.table : null,
        }),
      )
      // La prévision n'est qu'une annonce : sans elle, la puce garde sa destination locale.
      .catch(() => {});
    previsions.current.set(visee, demande);
    return demande;
  }

  const attendrePrevisions = () =>
    Promise.all(courantes.current.map((p) => previsions.current.get(p.cle)));

  function joindre(fichiers: File[]) {
    const suite = ajouterPuces(courantes.current, fichiers, () => ++cle.current);
    changer(suite.puces);
    for (const puce of suite.ajoutees) {
      if (puce.destination !== "refuse") void prevoir(puce.cle, puce.fichier.name);
    }
    setAvis(suite.refuses > 0 ? `${MAX_PIECES_PAR_MESSAGE} pièces au plus par message.` : null);
  }

  async function deposerUne(puce: Puce): Promise<boolean> {
    const { fichier, feuille } = puce;
    modifier(puce.cle, { enDepot: true, erreur: null });
    try {
      let reference: PieceJointe;
      if (puce.destination === "document") {
        const fiche = await ajouterDocument(projet, fichier);
        reference = { nature: "document", id: fiche.id, nom: fichier.name };
      } else {
        const resultat = await ajouterSource(projet, fichier, feuille);
        if (estFeuilleAChoisir(resultat)) {
          // La table dépendra de la feuille : l'annonce faite pour le classeur ne vaut plus.
          modifier(puce.cle, {
            enDepot: false,
            feuilles: resultat.feuilles,
            table: null,
            remplace: null,
          });
          return false;
        }
        reference = { nature: "source", id: resultat.table, nom: fichier.name };
      }
      modifier(puce.cle, { enDepot: false, reference });
      setFraiches((f) => [...f, reference]);
      return true;
    } catch (e) {
      modifier(puce.cle, { enDepot: false, erreur: messageErreur(e) });
      return false;
    }
  }

  const enAttente = () =>
    courantes.current.filter((p) => p.destination !== "refuse" && !p.reference);

  /** Dépose un à un les fichiers qui ne sont pas encore dans le projet. */
  async function deposer(): Promise<"complet" | "choix" | "refus"> {
    let depose = false;
    const tentees = new Set<number>();
    // Relue à chaque tour : une pièce ajoutée pendant un dépôt part avec les autres.
    for (;;) {
      await attendrePrevisions();
      // Conversation ou projet quitté : on ne dépose plus rien.
      if (!monte.current) break;
      const doublons = memesSources(courantes.current);
      if (doublons.size > 0) {
        for (const [visee, erreur] of doublons) modifier(visee, { erreur });
        break;
      }
      const puce = enAttente().find((p) => !tentees.has(p.cle));
      if (!puce) break;
      tentees.add(puce.cle);
      if ((puce.feuilles && !puce.feuille) || (enFile && remplacementAConfirmer(puce))) continue;
      if (await deposerUne(puce)) depose = true;
    }
    if (depose) onDepose?.();
    // Jugé sur les puces encore là : une pièce retirée pendant les dépôts ne retient rien.
    const reste = enAttente();
    if (reste.length === 0) return "complet";
    return reste.some((p) => p.erreur !== null) ? "refus" : "choix";
  }

  /** Dépose ce qui reste à déposer, puis rend la main à `onPret` si rien ne retient le message. */
  async function preparer() {
    if (enPreparation.current) return;
    enPreparation.current = true;
    feuilleAttendue.current = false;
    setOccupe(true);
    let relancer = false;
    try {
      // Reprises d'une saisie envoyée avant la réponse de leur prévision : elle est redemandée ici.
      for (const p of courantes.current) {
        const attendue = p.destination === "source" && p.table === null && !p.feuilles;
        if (attendue && !p.reference && !previsions.current.has(p.cle)) {
          void prevoir(p.cle, p.fichier.name, p.feuille);
        }
      }
      const issue = await deposer();
      if (issue === "choix") {
        await attendrePrevisions();
        const reste = enAttente();
        // Toutes les feuilles ont été choisies pendant le dépôt des autres fichiers.
        const choisies = reste.every((p) => p.feuille && !p.feuilles);
        relancer = choisies && !reste.some((p) => p.remplace);
        feuilleAttendue.current = !choisies;
      } else if (issue === "complet" && monte.current) {
        pret.current(courantes.current.flatMap((p) => (p.reference ? [p.reference] : [])));
      }
    } finally {
      enPreparation.current = false;
      setOccupe(false);
    }
    if (relancer && monte.current) await preparer();
  }

  /**
   * La table dépend de la feuille. Le message qui attendait ce choix part sans second clic, sauf si
   * la feuille remplace une source : l'annonce s'affiche et « Envoyer » confirme.
   */
  async function choisirFeuille(visee: number, feuille: string) {
    const nom = courantes.current.find((p) => p.cle === visee)?.fichier.name;
    if (nom === undefined) return;
    modifier(visee, { feuille, feuilles: null });
    await prevoir(visee, nom, feuille);
    if (!feuilleAttendue.current || !monte.current) return;
    if (courantes.current.find((p) => p.cle === visee)?.remplace) feuilleAttendue.current = false;
    else await preparer();
  }

  return {
    puces,
    joindre,
    preparer,
    occupe,
    avis,
    signaler: setAvis,
    estAbsente: (piece: PieceJointe) =>
      pieceAbsente(piece, sources, documents) &&
      !fraiches.some((p) => p.nature === piece.nature && p.id === piece.id),
    retirer: (visee: number) => {
      feuilleAttendue.current = false;
      setAvis(null);
      changer(courantes.current.filter((p) => p.cle !== visee));
    },
    choisirFeuille: (visee: number, feuille: string) => void choisirFeuille(visee, feuille),
    /** Dans la file : les remplacements affichés sont voulus, le dépôt reprend. */
    confirmerRemplacements: () => {
      changer(courantes.current.map((p) => ({ ...p, remplaceVu: p.remplace })));
      return preparer();
    },
    /** Vide la saisie et rend ce qu'elle portait, pour `restaurer` après un échec. */
    vider: () => {
      const avant = courantes.current;
      setAvis(null);
      changer([]);
      return avant;
    },
    restaurer: changer,
    /** Pièces déposées depuis la file : dans le projet, même s'il n'est pas encore relu. */
    noterDeposees: (pieces: PieceJointe[]) => setFraiches((f) => [...f, ...pieces]),
  };
}
