import {
  memo,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type WheelEvent,
} from "react";
import { useMessageMetadata, useStream, type AssembledToolCall } from "@langchain/react";
import { AIMessage, HumanMessage, ToolMessage, type BaseMessage } from "@langchain/core/messages";
import { seedToolCallsFromMessages, toMessageDict } from "@langchain/langgraph-sdk/ui";
import { ArrowDown, Bot, MessageSquarePlus } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import { ASSISTANT_ID } from "@/lib/agent";
import { adresseDesFlux } from "@/lib/flux";
import {
  arreterTours,
  creerConversation,
  lancerTour,
  LONGUEUR_TITRE,
  pointAvantMessage,
} from "@/lib/conversations";
import {
  cleBrouillon,
  deplacerBrouillon,
  ecrireBrouillon,
  etatLocal,
  lireBrouillon,
  modifierEtatLocal,
} from "@/lib/etatInterface";
import {
  listerAgents,
  listerSkills,
  type AgentUtilisateur,
  type RequeteCertifiee,
} from "@/lib/projets";
import { focaliserSaisie, type DemandeFocus } from "@/lib/repliFocus";
import { useDernier } from "@/lib/useDernier";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { agentChange, agentDeReponse, agentDuFil, type AgentsParTour } from "./agents";
import {
  arretDe,
  arretsDuFil,
  arretsSous,
  garderArrets,
  sansArretsDepuis,
  type Arret,
} from "./arrets";
import { idsPerdus, preparerEnvoi, suiteReessayer, type Envoi } from "./envois";
import { useLectureFil } from "./useLectureFil";
import { estCertifiee } from "@/features/parametres/certifiees";
import { LIENS_DIRECTS, type CibleParametres } from "@/features/parametres/rubriques";
import { usePontChat } from "@/features/palette/pontChat";
import { classes, declencheurBarre, lienRubrique, messageErreur } from "@/lib/ui";
import { requeteCommande, type SkillCommande } from "./commandes";
import { commandeSaisie, refusCommandeAvecTexte, traiterEnvoiSaisie } from "./commandesSaisie";
import { Affichage } from "./Affichage";
import { EnTeteCout } from "./EnTeteCout";
import { EtapesTour } from "./EtapesTour";
import { FileMessages } from "./FileMessages";
import { Markdown, MarkdownEnCours } from "./Markdown";
import { BlocReflexion } from "./BlocReflexion";
import { LigneEtat } from "./LigneEtat";
import { useTexteFluide } from "./useTexteFluide";
import {
  appelsEnPreparation,
  creerChronoReflexion,
  raisonnementDe,
  reflexionEnCours,
  type ChronoReflexion,
} from "./fluxTour";
import { PiedReponse } from "./PiedReponse";
import { PreuveNombre, type PreuveSelectionnee } from "./PreuveNombre";
import { PuceSkill } from "./PuceSkill";
import { BandeauModification } from "./BandeauModification";
import { BulleUtilisateur } from "./BulleUtilisateur";
import { EtatVideConversation, usePropositions } from "./EtatVideConversation";
import { SuitesTour } from "./SuitesTour";
import {
  annulerModification,
  brouillonAGarder,
  demarrerModification,
  devantBrouillon,
  peutModifierMessage,
  validerModification,
  type EditionEnCours,
} from "./editionMessage";
import { enregistrerJonction, ouvrirSelecteurDepot } from "@/features/depot/pontDepot";
import type { ActionSupport } from "@/features/support/actionDemandee";
import { ACTIONS_SUPPORT } from "./ouvrirSuite";
import { appliquerPuceSkill } from "./suggestionSkill";
import {
  clicProposition,
  clicSuite,
  etatDesEtapes,
  etatVideConversation,
  suitesDuTour,
  type ActionPanneau,
} from "./suggestions";
import { AideSaisie, SaisieMessage } from "./SaisieMessage";
import { AvertissementAucunLocal, SelecteurModele } from "./ChoixModele";
import { SelecteurReflexion } from "./SelecteurReflexion";
import { champRaisonnement } from "./reflexion";
import { BoutonEnvoi } from "./BoutonEnvoi";
import { ChoixModeleDefaut } from "@/features/modeleDefaut/ChoixModeleDefaut";
import { defautAChoisir, raisonEnvoiBloque } from "@/features/modeleDefaut/modeleDefaut";
import { etatAucunModeleLocal } from "./modeleLocal";
import { origineModele } from "./selecteurModele";
import { useReflexion } from "./useReflexion";
import { CarteValidation, lireValidation, nombreDemandes, type Decision } from "./Validation";
import { LienDetailTour } from "./VoletDetailTour";
import {
  chiffresDuMessage,
  texteBrutMessage,
  type CelluleChiffre,
  type NombreConversation,
} from "./chiffres";
import {
  actionALEnvoi,
  actionAuMorceau,
  aRemonte,
  boutonAllerEnBas,
  espaceAncrage,
  estEnBas,
  modeSuivant,
  type EvenementDefilement,
  type ModeDefilement,
} from "./defilement";
import { dernierSupport } from "./dernierSupport";
import { indiceLienDetail } from "./detailTour";
import { affichageErreur, erreurAffichee } from "./erreurs";
import {
  analyseDeAppel,
  etapeDeAppel,
  litUneAnalyse,
  messagesOutilDuFil,
  OUTIL_TABLEAU,
} from "./etapes";
import {
  aiguillerEnvoi,
  finirDepot,
  MAX_FILE,
  modifierDansLaFile,
  prochainEnvoi,
  sansVides,
  supprimerDeLaFile,
  textesEcrits,
  type EntreeFile,
} from "./file";
import {
  creerMessage,
  lirePieces,
  texteDesPuces,
  texteParDefaut,
  type PieceJointe,
} from "./pieces";
import { DepotEnFile } from "./DepotEnFile";
import { BoutonJoindre, ListePieces, PucesPieces } from "./PucesPieces";
import { usePieces } from "./usePieces";
import { entreeReessayer } from "./reessayer";
import { budgetAtteint, dernierEnvoye, derniereQuestion } from "./poursuite";
import {
  annonceBandeau,
  bandeauRelais,
  seuilDuRelais,
  suiteExistante,
  texteBudgetFil,
  type MotifRelais,
} from "./compaction";
import { DocumentsCharges } from "./ListeDocumentsCharges";
import { documentsCharges, reponseDuDernierTour } from "./documentsCharges";
import { BandeauRelais } from "./BandeauRelais";
import { LiensRelais } from "./LiensRelais";
import { filPourRelais } from "./relaisFil";
import { useRelais } from "./useRelais";
import { silenceDuTour, textesAttente } from "./tour";
import { tableauAOuvrir } from "./tableauxDuFil";
import type { AgentState, Artefact, TableauDuFil } from "./types";
import { messagesPourConfirmation } from "./modeleFil";
import { useFilEnAttente, type EtatAttente } from "./useFilEnAttente";
import { useTourNonSuivi } from "./useTourNonSuivi";
import { useTourStable } from "./useTourStable";
import { useModeleConversation } from "./useModeleConversation";
import { useNotificationsTour } from "./useNotificationsTour";
import { useAnnonce, useStatutDiffere } from "./useStatutTour";

interface Props {
  projet: string;
  nomProjet?: string;
  /** Le bouton d'ouverture de la barre est posé sur le coin de l'en-tête : on lui laisse la place. */
  reserverBouton?: boolean;
  /** « Nouvelle conversation » dans l'en-tête : faux quand la barre le montre déjà (spec 107). */
  boutonNouvelle?: boolean;
  /** Le projet ouvert est archivé : l'en-tête le dit et propose de le désarchiver. */
  projetArchive?: boolean;
  onDesarchiverProjet?: () => void;
  /** Fil à rouvrir ; null pour une conversation neuve (le fil naît au premier message). */
  threadId: string | null;
  /** La conversation est ouverte par un geste : la saisie prend le focus au montage. */
  focusDemande?: DemandeFocus | null;
  /** Le fil vient d'être créé, au premier message. */
  onCree: (threadId: string) => void;
  /** Un support vient d'être produit dans ce fil. */
  onArtefact: (artefact: Artefact) => void;
  /** Ouvre un support du fil, après confirmation s'il y a une édition à perdre. */
  onOuvrirSupport: (artefact: Artefact) => void;
  /** Spec 46 : un support vient d'être composé pendant un tour (pas à la réouverture du fil). */
  onSupportCompose?: (artefact: Artefact) => void;
  /** Spec 112 : id du tableau de bord affiché à droite, envoyé avec chaque message. */
  tableauOuvert?: string | null;
  /** Un tableau de bord du fil : composé ou modifié à l'instant (`enTour`), ou retrouvé à la réouverture. */
  onTableau?: (tableau: TableauDuFil, enTour: boolean) => void;
  /** Ouvre un tableau de bord du fil, après confirmation s'il y a une édition à perdre. */
  onOuvrirTableau?: (tableau: TableauDuFil) => void;
  /** Spec 46 : le fil est archivé, « Modifier » est indisponible. */
  filArchive?: boolean;
  /** Spec 44 : le projet a au moins une source ; `undefined` tant qu'il n'est pas lu. */
  aDesSources?: boolean;
  /** Spec 46 : le tour d'un fil commence ou finit (pastille de la liste des conversations). */
  onTour?: (fil: string, enCours: boolean) => void;
  onNouvelleConversation: () => void;
  /** Une note vient d'être retenue : le projet doit être relu pour sa mémoire. */
  onMemoire: () => void;
  /** Documents du projet : liste de la complétion de `@` et noms de la ligne « Lu ». */
  documents?: { id: string; titre: string }[];
  /** Tables du projet ; `undefined` tant qu'il n'est pas lu. Sert à griser une pièce supprimée. */
  sources?: string[];
  /** Tables liées à un fichier du poste (spec 90). */
  sourcesLiees?: string[];
  /** Spec 92 : ajouts de ce fil déjà annulés, par id d'appel. */
  annules?: string[];
  /** Requêtes certifiées du projet (spec 30). */
  certifiees?: RequeteCertifiee[];
  /** La fenêtre Paramètres est ouverte : la liste des agents se relit à sa fermeture. */
  parametresOuverts?: boolean;
  /** Lien direct : ouvre les Paramètres sur une rubrique (spec 13). */
  onOuvrirParametres?: (rubrique: string, cible?: CibleParametres) => void;
  /** Spec 49 : une source vient d'être enregistrée depuis un collage, le projet doit être relu. */
  onSourceAjoutee?: () => void;
  /** Spec 49 : un clic sur une notification ramène la fenêtre sur ce fil. */
  onOuvrirFil?: (fil: string) => void;
  /** Spec 54 : un fil neuf vient d'être créé par un relais ; l'ouvrir et relire la liste. */
  onRelais?: (fil: string) => void;
  /**
   * Spec 54 : passe par la confirmation de sortie d'une édition de support AVANT de créer le fil
   * neuf (annuler ne laisse alors aucun fil orphelin). Sans elle, l'action part tout de suite.
   */
  avantRelais?: (action: () => void) => void;
  /** Spec 44 : une suite ouvre le support de ce tour et lui demande une action. */
  onActionSupport?: (action: ActionSupport, support: Artefact | null) => void;
  /** Spec 54 : conversations du projet, pour « Suite de » et « Poursuivie dans ». */
  fils?: { id: string; titre: string; suiteDe?: string }[];
  /** Spec 49 : conversation sous 480 px, le sélecteur d'agent et de modèle passe sous la saisie. */
  selecteurSousSaisie?: boolean;
}

const SANS_AGENT = "__analyste";

/** Réponse en cours de flux : seule elle se rend à chaque image du tampon (spec 83). */
const ReponseEnCours = memo(function ReponseEnCours({ texte }: { texte: string }) {
  const montre = useTexteFluide(texte, true);
  return <MarkdownEnCours>{montre}</MarkdownEnCours>;
});

function TourArrete({ texte }: { texte: string }) {
  return (
    <li className="grid grid-cols-1 gap-2">
      {texte ? <Markdown>{texte}</Markdown> : null}
      <p className="text-caption text-mute">Arrêté</p>
    </li>
  );
}

/**
 * Une conversation du projet : un fil, monté une fois. Pour un fil neuf, le parent
 * change la clé du composant.
 */
export function Chat({
  projet,
  nomProjet,
  reserverBouton,
  boutonNouvelle = true,
  projetArchive,
  onDesarchiverProjet,
  threadId,
  focusDemande,
  onCree,
  onArtefact,
  onOuvrirSupport,
  onSupportCompose,
  tableauOuvert = null,
  onTableau,
  onOuvrirTableau,
  filArchive = false,
  aDesSources,
  onTour,
  onNouvelleConversation,
  onMemoire,
  documents: documentsLus,
  sources,
  sourcesLiees,
  annules,
  certifiees,
  parametresOuverts = false,
  onOuvrirParametres,
  onSourceAjoutee,
  onOuvrirFil,
  onRelais,
  avantRelais,
  onActionSupport,
  fils = [],
  selecteurSousSaisie = false,
}: Props) {
  const documents = documentsLus ?? [];
  useEffect(() => {
    if (focusDemande) focaliserSaisie(focusDemande);
  }, [focusDemande]);
  // `threadId` ne change pas pendant la vie du composant : un fil créé au premier message
  // est passé à `submit`, qui rattache le flux à ce fil. Un fil dont le tour n'a pas commencé est
  // détaché le temps de l'attente : le SDK le relit quand il est rattaché.
  const [filRouvert] = useState(threadId);
  const [etatAttente, setEtatAttente] = useState<EtatAttente>("non");
  // « Réessayer » après une lecture en échec : le SDK ne relit qu'un fil détaché puis rattaché.
  const [relecture, setRelecture] = useState<"non" | "detache" | "relu">("non");
  useEffect(() => {
    if (relecture !== "detache") return;
    const minuteur = window.setTimeout(() => setRelecture("relu"), 0);
    return () => window.clearTimeout(minuteur);
  }, [relecture]);
  const flux = useStream<AgentState>({
    apiUrl: adresseDesFlux(),
    assistantId: ASSISTANT_ID,
    threadId: etatAttente === "attente" || relecture === "detache" ? null : threadId,
  });
  // Messages que l'agent n'a jamais reçus et auxquels l'utilisateur a renoncé : le SDK les garde
  // affichés jusqu'au tour suivant.
  const [abandonnes, setAbandonnes] = useState<readonly (string | undefined)[]>([]);
  // Dernier envoi. Tant que l'agent ne l'a pas reçu (connexion coupée, tour arrêté dans la file), il
  // repart tel quel, du même point de reprise : avec le prochain message, ou seul par « Réessayer ».
  const [envoi, setEnvoi] = useState<Envoi | null>(null);
  const [arrete, setArrete] = useState(false);
  const fluxEnCours = useTourStable(
    flux.isLoading,
    filRouvert !== null && envoi === null && !arrete && !flux.error,
  );
  const stream = useMemo(
    () =>
      abandonnes.length === 0 && fluxEnCours === flux.isLoading
        ? flux
        : {
            ...flux,
            isLoading: fluxEnCours,
            messages: flux.messages.filter((m) => !abandonnes.includes(m.id)),
          },
    [flux, abandonnes, fluxEnCours],
  );
  // Brouillon gardé par fil ; pour « nouvelle conversation », par projet. Un fil créé au premier
  // message prend sa propre clé (`lancer`).
  const cleDraft = useRef(cleBrouillon({ threadId, projet }));
  const [draft, setDraftLocal] = useState(() =>
    lireBrouillon(etatLocal(), cleBrouillon({ threadId, projet })),
  );
  const lireDraft = useDernier(draft);
  const lireTableauOuvert = useDernier(tableauOuvert);
  // Une modification de message est en cours : son texte n'est pas gardé comme brouillon du fil.
  const modificationOuverte = useRef(false);
  // Un geste sans effet sur la saisie dit pourquoi, jusqu'à la prochaine frappe.
  const [avisSaisie, setAvisSaisie] = useState<string | null>(null);
  const setDraft = useCallback((texte: string) => {
    setDraftLocal(texte);
    setAvisSaisie(null);
    const garde = brouillonAGarder(modificationOuverte.current, texte);
    if (garde !== null) modifierEtatLocal((etat) => ecrireBrouillon(etat, cleDraft.current, garde));
  }, []);
  // File des messages envoyés pendant un tour (spec 09) ; « Arrêter » la garde sans l'envoyer.
  const [file, setFile] = useState<EntreeFile[]>([]);
  const [fileEnEdition, setFileEnEdition] = useState<string | null>(null);
  // Message refusé par une file pleine : à part des erreurs, la phrase ne retient pas la file. Elle
  // s'efface dès qu'une place se libère.
  const [refusFile, setRefusFile] = useState<string | null>(null);
  if (refusFile !== null && file.length < MAX_FILE) setRefusFile(null);
  const dernierHumainEnvoye = dernierEnvoye(stream.messages);
  const statutEnvoi = useMessageMetadata(stream, dernierHumainEnvoye?.id)?.optimisticStatus;
  const lireStatutEnvoi = useDernier(statutEnvoi);
  const nonRecu = statutEnvoi === "failed" ? envoi : null;
  // Relu après chaque attente de `lancer` : « Arrêter » vaut aussi avant que le tour parte.
  const arretDemande = useRef(false);
  const [arrets, setArrets] = useState(() => arretsDuFil(threadId));
  // La conversation peut être quittée pendant que son message se prépare.
  const monte = useRef(true);
  useEffect(() => {
    monte.current = true;
    return () => {
      monte.current = false;
    };
  }, []);
  // Entre l'appel de `submit` et la fin du flux : `isLoading` seul laisse un trou à l'envoi.
  const [lancement, setLancement] = useState(false);
  // Début du tour pour le chronomètre de la ligne d'état (spec 83), posé à l'envoi seulement.
  const [debutTour, setDebutTour] = useState<number | null>(null);
  // Spec 83 : un chronomètre de réflexion par message du flux, et un compteur de rendu quand une
  // durée devient connue.
  const [chronosReflexion] = useState(() => new Map<string, ChronoReflexion>());
  const [, setVersionReflexion] = useState(0);
  // Réglage « Résumer » ou « Tout montrer » : relu quand la fenêtre Paramètres se ferme.
  const [affichage, setAffichage] = useState(() => etatLocal().affichageEtapes);
  // Spec 44 : réglage « Proposer des questions », relu quand la fenêtre Paramètres se ferme.
  const [proposer, setProposer] = useState(() => etatLocal().proposerQuestions);
  const [parametresVus, setParametresVus] = useState(parametresOuverts);
  if (parametresVus !== parametresOuverts) {
    setParametresVus(parametresOuverts);
    if (!parametresOuverts) {
      setAffichage(etatLocal().affichageEtapes);
      setProposer(etatLocal().proposerQuestions);
    }
  }
  // `null` tant que la liste n'a pas été lue : la liste `/` vide n'est pas annoncée trop tôt.
  const [skills, setSkills] = useState<SkillCommande[] | null>(null);
  // Les skills se relisent à chaque ouverture de la liste : un skill créé ou désactivé dans les
  // paramètres y est pris en compte. Un refus de l'agent laisse la liste vide.
  const listeOuverte = requeteCommande(draft) !== null;
  useEffect(() => {
    if (!listeOuverte) return;
    let annule = false;
    listerSkills(projet)
      .then((liste) => {
        if (!annule) setSkills(liste.filter((s) => s.actif));
      })
      .catch(() => {
        // Liste illisible (serveur arrêté) : ni propositions ni « aucun skill ».
        if (!annule) setSkills(null);
      });
    return () => {
      annule = true;
    };
  }, [listeOuverte, projet]);
  // Agents de l'utilisateur (spec 20) : liste relue au montage, à la fermeture des paramètres et
  // à l'ouverture du sélecteur ; choix gardé par tour pour nommer l'agent de chaque réponse.
  const [agentsLus, setAgentsLus] = useState<AgentUtilisateur[] | null>(null);
  const agents = agentsLus ?? [];
  // `undefined` : rien de choisi ici, le fil garde le sien.
  const [agent, setAgent] = useState<string | null | undefined>(undefined);
  const [agentsParTour, setAgentsParTour] = useState<AgentsParTour>({});
  const relireAgents = useCallback(
    (estAnnule: () => boolean = () => false) => {
      listerAgents(projet)
        .then((liste) => {
          if (!estAnnule()) setAgentsLus(liste);
        })
        .catch(() => {
          // Serveur indisponible : la dernière liste lue reste.
        });
    },
    [projet],
  );
  useEffect(() => {
    if (parametresOuverts) return;
    let annule = false;
    relireAgents(() => annule);
    return () => {
      annule = true;
    };
  }, [relireAgents, parametresOuverts]);
  const { agent: agentChoisi, disparu: agentDisparu } = agentDuFil(
    agent,
    stream.values?.agent_utilisateur,
    agentsLus?.map((a) => a.nom) ?? null,
  );
  // Le tour de ce fil attend le sien : l'attente se dit, et un message envoyé entre dans la file.
  const filEnAttente = etatAttente !== "non" && stream.messages.length === 0;
  // L'agent, le modèle et le niveau d'un fil rouvert ne sont connus qu'une fois son état lu : une
  // lecture en cours ou en échec n'en dit rien. Leur clé n'est alors pas envoyée, le serveur garde
  // ceux du fil, sauf si l'utilisateur vient de choisir.
  const lecture = useLectureFil(stream.hydrationPromise, statutEnvoi === "sent");
  const etatLu =
    (filRouvert === null && relecture === "non") ||
    (lecture === "lu" && relecture !== "detache" && !filEnAttente);
  const agentConnu =
    agent !== undefined || etatLu || stream.values?.agent_utilisateur !== undefined;
  const modeleAgent =
    (agentChoisi ? agents.find((a) => a.nom === agentChoisi)?.modele : null) ?? null;
  // Un choix de modèle vaut jusqu'à ce que l'agent reçoive un message : une panne ne l'use pas.
  const humainsRecus =
    stream.messages.filter((m) => HumanMessage.isInstance(m)).length - idsPerdus(nonRecu).length;
  const {
    catalogue: catalogueModeles,
    modeleProjet,
    sensible: projetSensible,
    modeleFil,
    changementsModele,
    choisirModele,
    rafraichirCatalogue,
  } = useModeleConversation(
    projet,
    parametresOuverts,
    stream.values?.modele,
    humainsRecus,
    stream.isLoading,
  );
  const modeleConnu = etatLu || modeleFil !== null;
  // Spec 61 : niveau de réflexion de la conversation, lu sur le modèle retenu pour le tour.
  const retenu =
    catalogueModeles && (modeleConnu || modeleAgent !== null)
      ? origineModele({
          agent: modeleAgent,
          fil: modeleFil,
          projet: modeleProjet,
          defaut: catalogueModeles.defaut,
        })
      : null;
  const modeleRetenu = retenu?.modele ?? null;
  // Spec 94 : le modèle par défaut reste à régler, rien ne part. Un fil en cours de lecture n'a pas
  // encore rendu son modèle : on attend, sinon la carte clignoterait à l'ouverture.
  const raisonBloquee =
    retenu && !stream.isThreadLoading
      ? raisonEnvoiBloque(catalogueModeles, retenu.origine, projetSensible)
      : null;
  const entreeRetenue = catalogueModeles?.modeles.find((m) => m.id === modeleRetenu);
  const niveauxModele = entreeRetenue?.capacites.niveaux_raisonnement ?? [];
  const niveauAgent =
    (agentChoisi ? agents.find((a) => a.nom === agentChoisi)?.raisonnement : null) ?? null;
  // Projet sensible sans modèle local : aucun modèle n'est utilisable, pas de sélecteur.
  const aucunModeleLocal = catalogueModeles
    ? etatAucunModeleLocal(catalogueModeles.modeles, projetSensible) !== null
    : false;
  const {
    niveau: niveauReflexion,
    choisir: choisirReflexion,
    resolu: reflexionResolue,
  } = useReflexion({
    modele: modeleRetenu,
    niveaux: niveauxModele,
    valeurFil: stream.values?.raisonnement,
    pret: entreeRetenue !== undefined && etatLu && !stream.isThreadLoading,
  });

  const [erreurFil, setErreurFil] = useState<string | null>(null);
  const [annonceLocale, setAnnonceLocale] = useState<{ n: number; texte: string }>({
    n: 0,
    texte: "",
  });
  const filCourant = useRef(threadId);
  const creation = useRef(false);
  const [preuveOuverte, setPreuveOuverte] = useState<PreuveSelectionnee | null>(null);
  const retourFocusPreuve = useRef<HTMLElement | null>(null);
  const ouvrirPreuve = useCallback((cellule: CelluleChiffre, entree: NombreConversation) => {
    retourFocusPreuve.current =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setPreuveOuverte({ cellule, entree });
  }, []);
  const obtenirFil = useCallback(() => filCourant.current, []);

  // Défilement à trois modes (spec 09) : suivre le bas, ancrer le nouveau tour, défilement libre.
  const defileur = useRef<HTMLDivElement>(null);
  const ancre = useRef<HTMLLIElement>(null);
  // Spec 63 : l'espace sous le dernier tour, posé au premier envoi et gardé jusqu'au suivant.
  const liste = useRef<HTMLOListElement>(null);
  const espace = useRef<HTMLLIElement>(null);
  const [espaceVisible, setEspaceVisible] = useState(false);
  const [deborde, setDeborde] = useState(false);
  const dernierDefilement = useRef(0);
  const dernierHauteur = useRef(0);
  const ajusterEspace = useCallback(() => {
    const element = defileur.current;
    const message = ancre.current;
    const vide = espace.current;
    if (!element || !message || !vide) return;
    const hauteur = espaceAncrage({
      hauteurVue: element.clientHeight,
      hautAncre: message.offsetTop,
      finContenu: vide.offsetTop,
    });
    // Un contenu qui vient de raccourcir (étapes repliées en fin de tour) rabat `scrollTop` sur
    // le bas de page pendant la mesure, avant que l'espace ne grandisse : la vue reprend sa
    // place. Un geste de l'utilisateur vers le haut ne colle pas au bas de page : il est laissé.
    const rabattu =
      element.scrollTop < dernierDefilement.current &&
      element.scrollTop + element.clientHeight >= element.scrollHeight - 1;
    // Appelé à chaque rendu : n'écrit (et ne force une mise en page) que si la hauteur change.
    // Spec 106 : le tour remplit la vue et continue dessous, sans que la vue le suive.
    setDeborde(hauteur === 0 && !estEnBas(element));
    const voulue = `${hauteur}px`;
    if (vide.style.height === voulue) return;
    vide.style.height = voulue;
    if (rabattu) element.scrollTop = dernierDefilement.current;
    dernierHauteur.current = element.scrollHeight;
  }, []);
  // Après chaque rendu et avant la peinture : aucune trame ne montre un espace en retard.
  useLayoutEffect(ajusterEspace);
  // Hors rendu (une étape se déplie, la fenêtre change), l'observateur prend le relais.
  useEffect(() => {
    const element = defileur.current;
    const contenu = liste.current;
    if (!espaceVisible || !element || !contenu || typeof ResizeObserver === "undefined") return;
    const observateur = new ResizeObserver(ajusterEspace);
    observateur.observe(element);
    observateur.observe(contenu);
    return () => observateur.disconnect();
  }, [espaceVisible, ajusterEspace]);
  const [mode, setMode] = useState<ModeDefilement>("suivre");
  const modeCourant = useRef<ModeDefilement>("suivre");
  const changerMode = useCallback((evenement: EvenementDefilement) => {
    const suivant = modeSuivant(modeCourant.current, evenement);
    modeCourant.current = suivant;
    setMode(suivant);
  }, []);
  const enFlux = stream.isLoading;
  // Spec 83 : le tampon du texte allonge la réponse entre deux morceaux. En mode « suivre »,
  // la vue reste en bas sans état React par image ; les autres modes ne bougent pas. Le mode est
  // lu dans la ref : un geste vers le haut compte dès l'image suivante, avant le rendu de `mode`.
  useEffect(() => {
    const element = defileur.current;
    const contenu = liste.current;
    // Hors flux (fil rouvert, repliable ouvert à la main), la vue ne bouge pas.
    if (!enFlux || !element || !contenu || typeof ResizeObserver === "undefined") return;
    const observateur = new ResizeObserver(() => {
      if (actionAuMorceau(modeCourant.current) !== "bas") return;
      element.scrollTop = element.scrollHeight;
      dernierDefilement.current = element.scrollTop;
      dernierHauteur.current = element.scrollHeight;
    });
    observateur.observe(contenu);
    return () => observateur.disconnect();
  }, [enFlux]);

  const artefacts = stream.values?.artefacts;
  const vus = useRef(0);
  // Spec 46 : un support qui arrive pendant un tour est composé ; à la réouverture d'un fil il
  // arrive hors tour et ne retitre rien.
  const tourDuFlux = useRef(false);
  useEffect(() => {
    tourDuFlux.current = stream.isLoading;
  }, [stream.isLoading]);
  // Spec 112 : un tableau de bord s'ouvre comme un support ; des deux, le dernier produit.
  const tableaux = stream.values?.tableaux_de_bord;
  const tableauxVus = useRef<ReadonlySet<string>>(new Set());
  const lireMessages = useDernier(stream.messages);
  useEffect(() => {
    const nombre = artefacts?.length ?? 0;
    const dernier = dernierSupport({ artefacts });
    const supportNouveau = dernier !== null && nombre > vus.current;
    vus.current = nombre;
    const ids = Object.keys(tableaux ?? {});
    const nouveaux = new Set(ids.filter((id) => !tableauxVus.current.has(id)));
    tableauxVus.current = new Set(ids);
    const appel =
      nouveaux.size > 0 ? tableauAOuvrir(lireMessages(), nouveaux, supportNouveau) : null;
    const tableau = appel === null ? undefined : tableaux?.[appel];
    if (supportNouveau) {
      if (!tableau) onArtefact(dernier);
      if (tourDuFlux.current) onSupportCompose?.(dernier);
    }
    if (tableau) onTableau?.(tableau, tourDuFlux.current);
  }, [artefacts, tableaux, lireMessages, onArtefact, onSupportCompose, onTableau]);

  const appels = useMemo(() => {
    const index = new Map<string, AssembledToolCall>();
    for (const appel of stream.toolCalls) index.set(appel.callId, appel);
    return index;
  }, [stream.toolCalls]);

  // Un morceau reçu, ou la fin du tour, qui montre d'un coup le texte en réserve et le pied de la
  // réponse : la vue reste en bas en mode « suivre », ne bouge pas sinon.
  useEffect(() => {
    const element = defileur.current;
    if (element && actionAuMorceau(mode) === "bas") {
      element.scrollTop = element.scrollHeight;
      dernierDefilement.current = element.scrollTop;
    }
    if (element) dernierHauteur.current = element.scrollHeight;
  }, [stream.messages, stream.toolCalls, mode, enFlux]);

  function surDefilement(element: HTMLDivElement) {
    const avant = dernierDefilement.current;
    const apres = element.scrollTop;
    const reduit = element.scrollHeight < dernierHauteur.current;
    dernierDefilement.current = apres;
    dernierHauteur.current = element.scrollHeight;
    // Une page qui raccourcit (fin de l'ancrage) fait redescendre `scrollTop` sans geste.
    if (reduit) return;
    if (aRemonte(avant, apres)) changerMode("remonte");
    // De retour en bas à la main : le suivi reprend.
    else if (apres > avant && modeCourant.current !== "suivre" && estEnBas(element)) {
      changerMode("aller-en-bas");
    }
  }

  function allerEnBas() {
    changerMode("aller-en-bas");
    const element = defileur.current;
    if (element) {
      element.scrollTop = element.scrollHeight;
      dernierDefilement.current = element.scrollTop;
    }
  }

  // La molette défile la conversation où que soit le pointeur dans la colonne, sauf sur une zone
  // qui défile elle-même (saisie longue, liste de complétion).
  function surMolette(event: WheelEvent<HTMLElement>) {
    const element = defileur.current;
    const cible = event.target;
    if (!element || !(cible instanceof Element) || element.contains(cible)) return;
    // Une fenêtre ou un menu (portails) fait remonter sa molette ici sans être dans la colonne.
    if (!event.currentTarget.contains(cible)) return;
    const propre = cible.closest("textarea, [role=listbox], [data-defilable]");
    if (propre && propre.scrollHeight > propre.clientHeight) return;
    element.scrollTop += event.deltaY;
  }

  // Le fil est interrompu : la valeur porte les actions à valider (middleware HITL).
  const interruption = stream.interrupt;
  const validation = useMemo(
    () => (interruption ? lireValidation(interruption.value ?? interruption) : null),
    [interruption],
  );
  const ecritureEnAttente =
    validation?.demandes.some((d) => d.nom === "memoriser" || d.nom === "enregistrer") ?? false;
  // Spec 92 : les demandes de la carte n'ont pas d'id d'appel. Les appels à carte du dernier
  // message de l'agent, dans leur ordre, leur correspondent.
  const enregistrements = stream.values?.enregistrements;
  const entreesDeCarte = () => {
    const dernier = [...stream.messages].reverse().find((m) => m.type === "ai");
    const appels = (dernier as { tool_calls?: { id?: string; name: string }[] } | undefined)
      ?.tool_calls;
    const restants = (appels ?? []).filter((a) => enregistrements?.[a.id ?? ""]?.carte);
    return (validation?.demandes ?? []).map((demande) => {
      const rang = restants.findIndex((a) => a.name === demande.nom);
      const [appel] = rang < 0 ? [] : restants.splice(rang, 1);
      return enregistrements?.[appel?.id ?? ""];
    });
  };
  // Une écriture directe n'a pas de carte : le projet se relit dès qu'un ajout est fait.
  const nombreEcrits = Object.values(enregistrements ?? {}).filter((e) => e.etat === "fait").length;
  useEffect(() => {
    if (nombreEcrits > 0) onMemoire();
  }, [nombreEcrits, onMemoire]);
  // Interruption abandonnée par l'utilisateur (« Abandonner ce tour ») : elle ne bloque plus la
  // saisie, quelle que soit l'issue de la reprise.
  const [abandon, setAbandon] = useState<{ pour: unknown; erreur: string | null } | null>(null);
  const cleInterruption: unknown = interruption ? (interruption.id ?? interruption) : null;
  const abandonnee = cleInterruption !== null && abandon?.pour === cleInterruption;
  const saisieBloquee = cleInterruption !== null && !abandonnee;
  // Après une décision sur la carte, la saisie reprend le focus dès qu'elle est de nouveau active.
  const decisionPrise = useRef(false);
  useEffect(() => {
    if (saisieBloquee || !decisionPrise.current) return;
    decisionPrise.current = false;
    focaliserSaisie({ siLibre: true });
  }, [saisieBloquee]);

  // Après « Retenir », la note est écrite quand le tour reprend puis se termine.
  const memoireARelire = useRef(false);
  const tourVu = useRef(false);
  const enCours = stream.isLoading;
  useEffect(() => {
    if (!enCours && memoireARelire.current && !interruption) {
      // Le tour n'a peut-être pas encore commencé : on attend d'avoir vu `isLoading` à vrai.
      if (!tourVu.current) return;
      memoireARelire.current = false;
      tourVu.current = false;
      onMemoire();
    }
    if (enCours && memoireARelire.current) tourVu.current = true;
  }, [enCours, interruption, onMemoire]);

  // Erreur classée (spec 09) : l'état `erreur` posé par l'agent, sinon l'erreur du flux classée.
  // Pendant un tour, celle du tour précédent n'est pas montrée.
  const erreurClassee = stream.isLoading
    ? null
    : erreurAffichee({ etat: stream.values, flux: stream.error });
  const affichageErr = erreurClassee ? affichageErreur(erreurClassee) : null;

  const tourEnCours = stream.isLoading || lancement;
  // Spec 107 : un message part, l'agent ne l'a pas encore reçu. Un dépôt lancé ici passerait avant lui.
  const dernierParti = envoi?.messages.at(-1)?.id;
  const envoiEnRoute =
    lancement &&
    (!stream.isLoading ||
      statutEnvoi === "pending" ||
      (dernierParti !== undefined && dernierHumainEnvoye?.id !== dernierParti));
  useFilEnAttente({
    fil: filRouvert,
    vide:
      stream.messages.length === 0 &&
      !stream.isThreadLoading &&
      !tourEnCours &&
      !stream.error &&
      relecture !== "detache",
    etat: etatAttente,
    definir: setEtatAttente,
  });
  const tourNonSuivi = useTourNonSuivi({
    fil: filRouvert,
    // Ni après un envoi d'ici, que le flux suit, ni après « Arrêter » : le tour finit de s'éteindre.
    auRepos:
      etatLu &&
      !tourEnCours &&
      !arrete &&
      envoi === null &&
      stream.messages.length > 0 &&
      !stream.error,
    reprendre: () => setRelecture("detache"),
  });
  const occupe = tourEnCours || filEnAttente || tourNonSuivi;
  useNotificationsTour({
    enCours: stream.isLoading,
    validation: ecritureEnAttente,
    erreur: erreurClassee?.classe ?? null,
    artefacts,
    obtenirFil,
    onOuvrirFil,
  });

  // Spec 46 : la liste des conversations suit le tour de ce fil, même quand on en affiche un autre.
  const enCoursFlux = stream.isLoading;
  useEffect(() => {
    const fil = filCourant.current;
    if (!fil || !onTour) return;
    onTour(fil, enCoursFlux);
    return () => {
      // Le fil quitté : son état vient désormais du serveur (statut `busy`).
      onTour(fil, false);
    };
  }, [enCoursFlux, onTour]);

  function changerArrets(suivants: Arret[]) {
    setArrets(suivants);
    if (filCourant.current) garderArrets(filCourant.current, suivants);
  }

  /** L'utilisateur renonce à un envoi que l'agent n'a jamais reçu : ses messages quittent le fil. */
  function oublierEnvoi(perdu: Envoi) {
    setAbandonnes((ids) => [...ids, ...idsPerdus(perdu)]);
    setEnvoi(null);
  }

  /**
   * Envoie un message à l'agent (crée le fil au premier), à la place de `cible` si elle est donnée
   * (spec 46) ; ou relance un envoi tel quel, sans message quand la question est déjà dans le fil.
   * Rend faux si rien n'est parti (fil non créé, point de reprise introuvable, « Arrêter » avant
   * l'envoi) ou si le modèle par défaut reste à régler (spec 94) : tous les envois passent ici.
   */
  async function lancer(
    demande: { message: HumanMessage; cible?: string } | { envoi: Envoi },
  ): Promise<boolean> {
    if (raisonBloquee !== null) return false;
    arretDemande.current = false;
    const renoncer = (e?: unknown) => {
      if (e !== undefined) setErreurFil(messageErreur(e));
      setLancement(false);
      return false;
    };
    setErreurFil(null);
    setArrete(false);
    changerMode("envoi");
    setEspaceVisible(true);
    // Posé avant la création du fil : le bouton d'envoi passe tout de suite à « Arrêter » au lieu
    // d'être désactivé pendant l'attente (le focus resterait sinon sur <body>).
    setLancement(true);
    setDebutTour(Date.now());
    if (!filCourant.current) {
      creation.current = true;
      try {
        const titre = "message" in demande ? demande.message.text : "";
        filCourant.current = await creerConversation(projet, titre);
      } catch (e) {
        return renoncer(e);
      } finally {
        creation.current = false;
      }
      // Conversation quittée entre-temps : le brouillon et la vue sont à celle d'après.
      if (monte.current) {
        // Le brouillon suit le fil, avec ce qui a pu être tapé pendant sa création.
        const cleProjet = cleDraft.current;
        const cleFil = cleBrouillon({ threadId: filCourant.current, projet });
        cleDraft.current = cleFil;
        modifierEtatLocal((etat) => deplacerBrouillon(etat, cleProjet, cleFil));
        onCree(filCourant.current);
      }
    }
    if (arretDemande.current) return renoncer();
    const fil = filCourant.current;
    let suivant: Envoi;
    try {
      // Spec 46 : le point d'avant la cible se lit dans l'historique du fil, au moment de l'envoi.
      suivant =
        "envoi" in demande
          ? demande.envoi
          : await preparerEnvoi({
              ...demande,
              nonRecu,
              affiches: stream.messages,
              lirePoint: (id, rang) => pointAvantMessage(fil, id, rang),
            });
    } catch (e) {
      return renoncer(e);
    }
    if (arretDemande.current) return renoncer();
    const { messages, point, tour } = suivant;
    const cible = "message" in demande ? demande.cible : undefined;
    if ("message" in demande || point !== null) {
      // Agent inconnu : rien à noter, l'état lu dira celui qui a répondu.
      if (agentConnu) {
        setAgentsParTour((choisis) => {
          // Les tours effacés par une modification ne gardent pas leur agent.
          const gardes =
            cible !== undefined || point !== null
              ? Object.fromEntries(Object.entries(choisis).filter(([rang]) => Number(rang) < tour))
              : // Fil rouvert : l'état ne nomme que l'agent du dernier tour, qui ne l'est plus.
                { [tour - 1]: stream.values?.agent_utilisateur ?? null, ...choisis };
          return { ...gardes, [tour]: agentChoisi };
        });
      }
      // L'analyste prend la suite d'un agent disparu : le message qui le dit s'efface.
      if (agentDisparu !== null) setAgent(null);
    }
    if (cible !== undefined) {
      // Une relance remplace tout ce qui suit la cible, dont un envoi jamais reçu.
      changerArrets(sansArretsDepuis(arrets, stream.messages, cible));
      if (nonRecu && !idsPerdus(nonRecu).includes(cible)) oublierEnvoi(nonRecu);
    }
    setEnvoi(suivant);
    const entree = {
      // `null` rétablit l'analyste par défaut : l'état garde sinon l'agent du tour précédent.
      ...(agentConnu ? entreeReessayer(projet, agentChoisi) : { projet }),
      // Spec 112 : lu au moment de l'envoi, pour tous les chemins, « Réessayer » et la file compris.
      // Toujours présent : `null` dit que le panneau est fermé, l'état garderait sinon le dernier.
      tableau_ouvert: lireTableauOuvert(),
      ...(modeleConnu ? { modele: modeleFil } : {}),
      // Spec 61 : niveau résolu, la clé est toujours présente (`null` : Auto), sinon le point
      // de reprise garde le niveau du message d'avant. Non résolu : pas de clé, le fil garde
      // son niveau.
      ...champRaisonnement(niveauReflexion, reflexionResolue),
    };
    if (!monte.current) {
      // Le flux est fermé avec la vue : le tour part sans être suivi, et la barre relit sa liste.
      await lancerTour(fil, { ...entree, messages: messages.map(toMessageDict) }, point).catch(
        () => {
          // Personne ne regarde ce fil : son texte y attend, dans la saisie.
          const cle = cleBrouillon({ threadId: fil, projet });
          const texte = messages.at(-1)?.text ?? "";
          modifierEtatLocal((etat) =>
            ecrireBrouillon(etat, cle, devantBrouillon(texte, lireBrouillon(etat, cle))),
          );
        },
      );
      onTour?.(fil, false);
      return true;
    }
    try {
      await stream.submit(
        messages.length > 0 ? { ...entree, messages } : entree,
        point === null ? { threadId: fil } : { threadId: fil, forkFrom: point },
      );
    } catch {
      // L'échec du flux arrive par `stream.error` : l'alerte le montre.
    } finally {
      setLancement(false);
    }
    return true;
  }

  // Une validation en attente (`memoriser`) ou une erreur retient la file.
  const validationEnAttente = saisieBloquee;
  const erreurBloquante = erreurClassee !== null || erreurFil !== null;

  // La file change aussi à la fin d'un dépôt, à tout moment : entrer et sortir partent de sa dernière
  // valeur, jamais de celle du rendu.
  const quitterLaFile = (entree: EntreeFile) => setFile((f) => f.filter((e) => e.id !== entree.id));
  function mettreEnFile(suite: readonly EntreeFile[]) {
    const ajoutee = suite.at(-1);
    if (ajoutee) setFile((f) => [...f, ajoutee]);
  }

  // Conversation quittée : la file disparaît avec elle, son texte attend dans la saisie du fil.
  const lireFile = useDernier(file);
  useEffect(() => {
    const cle = cleDraft;
    return () => {
      const textes = textesEcrits(lireFile());
      if (textes === "") return;
      modifierEtatLocal((etat) =>
        ecrireBrouillon(
          etat,
          cle.current,
          devantBrouillon(textes, lireBrouillon(etat, cle.current)),
        ),
      );
    };
  }, [lireFile]);

  async function lancerDeLaFile(entree: EntreeFile) {
    if (!(await lancer({ message: creerMessage(entree.texte, entree.pieces) }))) {
      setFile((f) => [entree, ...f]);
    }
  }

  // À la fin du tour, le premier message de la file part, puis les suivants, un par tour.
  useEffect(() => {
    // Spec 94 : la file attend un modèle ; elle repart quand il est choisi.
    if (raisonBloquee !== null) return;
    const suite = prochainEnvoi(file, {
      tourEnCours: occupe,
      validationEnAttente,
      erreur: erreurBloquante,
      arrete,
      enEdition: fileEnEdition,
    });
    if (!suite) return;
    // Au tour de rendu suivant : `lancement` passe à vrai avant que la file ne soit relue.
    const minuteur = window.setTimeout(() => {
      quitterLaFile(suite.message);
      void lancerDeLaFile(suite.message);
    }, 0);
    return () => window.clearTimeout(minuteur);
    // `lancerDeLaFile` ne change pas ce qui décide de l'envoi.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file, fileEnEdition, occupe, validationEnAttente, erreurBloquante, arrete, raisonBloquee]);

  // Spec 46 : modifier un message de l'utilisateur et relancer depuis le point de reprise d'avant lui.
  const [edition, setEdition] = useState<{
    edition: EditionEnCours;
    /** Spec 91 : la modification garde les pièces du message, sans nouveau dépôt. */
    pieces: PieceJointe[];
    /** Envoyée, et jamais reçue par l'agent : rouverte pour être renvoyée. */
    perdue?: boolean;
  } | null>(null);
  const modifiable = peutModifierMessage({
    tourEnCours,
    validationEnAttente: saisieBloquee,
    filArchive,
  });

  // Ouvre ou ferme la modification : la ref décide si la saisie est gardée comme brouillon.
  function definirEdition(suivante: typeof edition) {
    modificationOuverte.current = suivante !== null;
    setEdition(suivante);
  }

  function modifierMessage(id: string, texte: string) {
    const debut = demarrerModification(
      { id, role: "user", texte },
      { tourEnCours, validationEnAttente: saisieBloquee, filArchive },
      draft,
    );
    if (!debut) return;
    const message = stream.messages.find((m) => m.id === id);
    setErreurFil(null);
    definirEdition({ edition: debut, pieces: message ? lirePieces(message) : [] });
    setDraft(debut.texteSaisie);
    setAnnonceLocale((a) => ({ n: a.n + 1, texte: debut.bandeau }));
    focaliserSaisie();
  }

  function annulerEdition() {
    if (!edition) return;
    const retour = annulerModification(edition.edition);
    pieces.signaler(null);
    // Le message d'origine reste dans le fil : la modification perdue n'en repartira pas.
    if (edition.perdue && nonRecu && !idsPerdus(nonRecu).includes(edition.edition.messageId)) {
      oublierEnvoi(nonRecu);
    }
    definirEdition(null);
    setDraft(retour.texteSaisie);
    focaliserSaisie();
  }

  /** Son envoi repart tel quel : la modification rouverte se ferme, la saisie d'avant revient. */
  function fermerModificationPerdue() {
    if (!edition?.perdue) return;
    definirEdition(null);
    setDraft(edition.edition.brouillonPrecedent);
  }

  /** Envoie une modification. Si rien n'arrive à l'agent, elle est rouverte avec son texte. */
  async function envoyerModification(encours: NonNullable<typeof edition>, texte: string) {
    const { messageId, brouillonPrecedent } = encours.edition;
    definirEdition(null);
    // Le brouillon d'avant la modification revient dans la saisie.
    setDraft(brouillonPrecedent);
    const message = creerMessage(texte.trim(), encours.pieces);
    const parti = await lancer({ message, cible: messageId });
    if (parti) {
      // Le statut de l'envoi se lit au rendu suivant. Un arrêt voulu ne rouvre rien.
      await new Promise((suite) => window.setTimeout(suite, 0));
      if (lireStatutEnvoi() !== "failed" || arretDemande.current) return;
    }
    // Un brouillon tapé pendant l'attente revient par « Annuler ».
    const rouverte = { ...encours.edition, brouillonPrecedent: lireDraft() };
    definirEdition({ ...encours, edition: rouverte, perdue: parti });
    setDraft(texte);
  }

  const pieces = usePieces({
    projet,
    sources,
    documents: documentsLus,
    onDepose: onSourceAjoutee,
    onPret: partirAvec,
  });

  function joindre(fichiers: File[]) {
    if (modificationOuverte.current) {
      pieces.signaler(
        "Les pièces d'un message envoyé ne changent pas. Annule la modification pour joindre.",
      );
      return;
    }
    pieces.joindre(fichiers);
  }
  // Les fichiers lâchés dans la fenêtre arrivent par le pont, toujours à la dernière version.
  const joindreRef = useRef(joindre);
  useEffect(() => {
    joindreRef.current = joindre;
  });
  useEffect(() => enregistrerJonction((fichiers) => joindreRef.current(fichiers)), []);

  /** Un message pas parti revient dans la saisie, avant ce qui a été tapé pendant l'attente. */
  function rendreTexte(texte: string) {
    // Conversation quittée : la saisie d'après a gardé son brouillon sous la même clé.
    const tape = monte.current ? lireDraft() : lireBrouillon(etatLocal(), cleDraft.current);
    setDraft(devantBrouillon(texte, tape));
  }

  /** Les pièces sont dans le projet : le message part, ou entre dans la file. */
  function partirAvec(jointes: PieceJointe[]) {
    // Entre-temps : modification ouverte, validation demandée ou modèle devenu indisponible.
    if (modificationOuverte.current || saisieBloquee || raisonBloquee !== null) return;
    const texte = draft.trim() || (jointes.length > 0 ? texteParDefaut(jointes) : "");
    const aiguillage = aiguillerEnvoi(
      { tourEnCours: occupe || creation.current, file },
      texte,
      jointes,
      crypto.randomUUID(),
    );
    if (aiguillage.action === "ignorer") return;
    if (aiguillage.action === "refuser") {
      setRefusFile(aiguillage.phrase);
      return;
    }
    const saisi = draft;
    setDraft("");
    const puces = pieces.vider();
    if (aiguillage.action === "mettre-en-file") {
      setErreurFil(null);
      mettreEnFile(aiguillage.file);
      return;
    }
    void lancer({ message: creerMessage(texte, jointes) }).then((parti) => {
      if (parti) return;
      rendreTexte(saisi);
      pieces.restaurer(puces);
    });
  }
  function envoyerAvecPieces() {
    const utiles = pieces.puces.some((p) => p.destination !== "refuse");
    if (!utiles && draft.trim() === "") return;
    // Spec 107 : pendant un tour, le serveur garde le dépôt jusqu'à sa fin. Le message entre dans la
    // file avec ses puces, qui se déposent sur sa ligne (`DepotEnFile`) ; la saisie est libre.
    const aiguillage = aiguillerEnvoi(
      { tourEnCours: occupe || creation.current, file },
      draft.trim() || texteDesPuces(pieces.puces),
      [],
      crypto.randomUUID(),
      pieces.puces.filter((p) => p.destination !== "refuse"),
    );
    if (aiguillage.action === "refuser") {
      setRefusFile(aiguillage.phrase);
      return;
    }
    setErreurFil(null);
    if (aiguillage.action === "mettre-en-file" && !pieces.occupe) {
      setDraft("");
      pieces.vider();
      mettreEnFile(aiguillage.file);
      return;
    }
    void pieces.preparer();
  }

  /** Les pièces d'un message de la file sont dans le projet : il peut partir à son tour. */
  function depotFini(id: string, jointes: PieceJointe[]) {
    pieces.noterDeposees(jointes);
    setFile((f) => finirDepot(f, id, jointes, fileEnEdition));
  }

  function envoyer() {
    // Avant tout dépôt de pièces : un message qui ne part pas n'écrit rien dans le projet.
    if (saisieBloquee || raisonBloquee !== null) return;
    if (edition) {
      const saisie =
        draft.trim() === "" && edition.pieces.length > 0 ? texteParDefaut(edition.pieces) : draft;
      const valide = validerModification(edition.edition, saisie);
      if (valide && !tourEnCours) void envoyerModification(edition, valide.texte);
      return;
    }
    // Rogné d'abord : une commande précédée d'espaces reste une commande.
    const texte = draft.trim();
    const refus = refusCommandeAvecTexte(texte);
    if (refus !== null) {
      setAvisSaisie(refus);
      return;
    }
    // Une commande locale (`/copier`…) ne part pas à l'agent et ne dépose rien.
    if (pieces.puces.length > 0 && commandeSaisie(texte) === null) {
      envoyerAvecPieces();
      return;
    }
    const resultat = traiterEnvoiSaisie(texte, {
      nouvelleConversation: onNouvelleConversation,
      ouvrirAnalyses: () => onOuvrirParametres?.("requetes-certifiees"),
      ouvrirUsage: () => {
        const boutonDetail = Array.from(
          defileur.current?.querySelectorAll<HTMLButtonElement>("button") ?? [],
        ).find((b) => b.textContent?.trim() === "Détail du tour");
        if (boutonDetail) boutonDetail.click();
        else onOuvrirParametres?.("usage");
      },
      copierDerniereReponse: () => {
        const contenu = derniereReponse ? texteBrutMessage(derniereReponse) : "";
        if (!contenu) {
          setAnnonceLocale((a) => ({ n: a.n + 1, texte: "Aucune réponse à copier." }));
          return;
        }
        void navigator.clipboard
          ?.writeText(contenu)
          .then(() => setAnnonceLocale((a) => ({ n: a.n + 1, texte: "Dernière réponse copiée." })))
          .catch(() =>
            setAnnonceLocale((a) => ({ n: a.n + 1, texte: "Impossible de copier la réponse." })),
          );
      },
      envoyerAgent: () => {
        const aiguillage = aiguillerEnvoi(
          { tourEnCours: occupe || creation.current, file },
          texte,
          [],
          crypto.randomUUID(),
        );
        if (aiguillage.action === "ignorer") return;
        if (aiguillage.action === "refuser") {
          setRefusFile(aiguillage.phrase);
          return;
        }
        setDraft("");
        if (aiguillage.action === "mettre-en-file") {
          setErreurFil(null);
          mettreEnFile(aiguillage.file);
          return;
        }
        void lancer({ message: creerMessage(texte) }).then((parti) => {
          if (!parti) rendreTexte(texte);
        });
      },
    });
    if (resultat.local) {
      setDraft("");
      setErreurFil(null);
    }
  }

  /** « Envoyer la file » : relance la file retenue par une erreur ou un arrêt, un message à la fois. */
  function envoyerLaFile() {
    if (raisonBloquee !== null) return;
    const suite = prochainEnvoi(file, {
      tourEnCours: false,
      validationEnAttente: false,
      erreur: false,
      arrete: false,
      enEdition: fileEnEdition,
    });
    if (!suite) return;
    fermerModificationPerdue();
    quitterLaFile(suite.message);
    void lancerDeLaFile(suite.message);
  }

  async function arreter() {
    arretDemande.current = true;
    setArrete(true);
    // Rien n'est encore parti : `lancer` rend la main à la fin de son attente.
    if (!stream.isLoading) return;
    // Un second appui, avant que le serveur ait répondu, n'ajoute rien.
    const arret = arrete ? null : arretDe(stream.messages);
    if (arret) changerArrets([...arrets, arret]);
    // Spec 107 : un tour lancé avant un rechargement n'a pas d'identifiant ici. Le SDK cesse de le
    // suivre sans l'arrêter : on demande au serveur ceux du fil.
    const fil = filCourant.current;
    const repris = !lancement && fil !== null;
    await Promise.all([repris ? arreterTours(fil).catch(() => {}) : null, stream.stop()]);
  }

  /** Après un message : la fin d'un tour arrêté, avec son texte si le fil ne l'a pas gardé. */
  function lignesArret(message: BaseMessage) {
    return arretsSous(message, stream.messages, arrets).map(({ id, texte }) => (
      <TourArrete key={`arret-${id}`} texte={id === message.id ? "" : texte} />
    ));
  }

  // « Réessayer » sous une erreur : le message n'est ni perdu ni doublé (`suiteReessayer`).
  function reessayer() {
    if (edition?.perdue) {
      // Rouverte après la panne, elle a pu être corrigée : c'est son texte d'aujourd'hui qui part.
      if (draft.trim() !== "" || edition.pieces.length > 0) {
        envoyer();
        return;
      }
      fermerModificationPerdue();
    }
    const suite = suiteReessayer({
      nonRecu,
      dernier: envoi,
      lectureEnEchec: lecture === "echec",
      affiches: stream.messages,
    });
    if (suite.action === "relire") {
      setEnvoi(null);
      setRelecture("detache");
    } else if (suite.action === "renvoyer") void lancer({ envoi: suite.envoi });
    else void lancer({ envoi: { messages: [], point: null, tour: nombreTours - 1 } });
  }

  // « Réessayer » après un refus d'outil : le tour est fini, sa réponse est dans le fil. La question
  // repart d'avant elle, comme une modification à texte égal.
  function reposerQuestion() {
    if (!dernierHumainEnvoye?.id) return;
    void lancer({
      message: creerMessage(dernierHumainEnvoye.text, lirePieces(dernierHumainEnvoye)),
      cible: dernierHumainEnvoye.id,
    });
  }

  // Spec 54 : budget atteint, ou fil long : « Poursuivre » ouvre un fil neuf avec un relais écrit
  // par le code. Le coût compte quand un prix est connu, les tokens sinon (`budgetAtteint`).
  const usageFil = stream.values?.usage;
  const budgetCoutFil = catalogueModeles?.budget_cout_par_fil;
  const budgetFinal = budgetAtteint({
    tokens: stream.values?.tokens,
    budget: stream.values?.budget,
    usage: usageFil,
    budgetCout: budgetCoutFil,
  });
  const bandeau = budgetFinal
    ? { texte: "", motif: "budget_atteint" as const }
    : bandeauRelais({
        tailleContexte: stream.values?.taille_contexte,
        tokens: stream.values?.tokens,
        budgetTokens: stream.values?.budget,
        cout: usageFil?.cout,
        origineCout: usageFil?.origine,
        budgetCout: budgetCoutFil,
        tokensSansPrix: usageFil?.tokens_sans_prix,
        seuilRelais: seuilDuRelais(catalogueModeles?.seuil_relais_tokens),
      });
  const motifBandeau = bandeau?.motif ?? null;
  // Le bandeau apparaît sans que rien ne le dise : la région vivante l'annonce une fois.
  const [motifAnnonce, setMotifAnnonce] = useState<MotifRelais | null>(null);
  if (motifBandeau !== motifAnnonce) {
    setMotifAnnonce(motifBandeau);
    if (motifBandeau) {
      setAnnonceLocale((a) => ({ n: a.n + 1, texte: annonceBandeau(motifBandeau) }));
    }
  }
  const suiteDuFil = threadId
    ? suiteExistante(
        { id: threadId, suite_de: fils.find((f) => f.id === threadId)?.suiteDe },
        fils.map((f) => ({ id: f.id, titre: f.titre, suite_de: f.suiteDe })),
      )
    : null;
  const { relais, poursuivre } = useRelais({
    projet,
    obtenirFil,
    construireFil: () =>
      filPourRelais({ messages: stream.messages, valeurs: stream.values, titre: titreDuFil() }),
    titreFil: titreDuFil,
    onOuvrir: (fil) => (onRelais ?? onOuvrirFil)?.(fil),
  });
  function titreDuFil(): string {
    const connu = fils.find((f) => f.id === obtenirFil())?.titre;
    if (connu) return connu;
    const premiere = stream.messages.find((m) => HumanMessage.isInstance(m))?.text ?? "";
    return premiere.split("\n")[0]?.slice(0, LONGUEUR_TITRE) ?? "";
  }

  // Rang du tour de chaque message : nombre de messages de l'utilisateur jusqu'à lui, moins un.
  let humains = 0;
  const tours = stream.messages.map((m) => (HumanMessage.isInstance(m) ? humains++ : humains - 1));
  const nombreTours = humains;
  const questions = stream.messages.filter((m) => HumanMessage.isInstance(m)).map((m) => m.text);
  const { tokens, budget, tokens_cache: tokensCache } = stream.values ?? {};
  // Documents chargés pour le dernier tour (spec 35), dits au-dessus de la dernière réponse.
  const lus = documentsCharges({
    ids: stream.values?.documents,
    detail: stream.values?.detail_du_tour?.queue?.documents,
    documents,
  });
  const derniereReponse = [...stream.messages]
    .reverse()
    .find((m) => AIMessage.isInstance(m) && Boolean(m.text));
  // Spec 40 : « contrôle non rejoué pour les anciens messages » ne vaut que pour un fil rouvert,
  // et se dit une seule fois (sous la première ancienne réponse), pas sous chacune.
  const indiceNoteAnciens = threadId
    ? stream.messages.findIndex(
        (m, i) =>
          AIMessage.isInstance(m) &&
          Boolean(m.text) &&
          !(m.tool_calls && m.tool_calls.length > 0) &&
          ((tours[i] ?? -1) < nombreTours - 1 || m !== derniereReponse),
      )
    : -1;
  const dernierHumain = stream.messages.reduce(
    (dernier, m, i) => (HumanMessage.isInstance(m) ? i : dernier),
    -1,
  );
  const detailDuTour = stream.values?.detail_du_tour ?? null;
  const indiceDetail = indiceLienDetail(
    stream.messages.map((m) =>
      HumanMessage.isInstance(m)
        ? "human"
        : AIMessage.isInstance(m) && Boolean(texteBrutMessage(m))
          ? "ai"
          : "autre",
    ),
    detailDuTour !== null && !stream.isLoading,
  );

  // Ancrage : à l'envoi, le message de l'utilisateur vient en haut de la vue. Avant la peinture,
  // et l'espace d'abord : sans lui la page serait trop courte pour monter le message.
  useLayoutEffect(() => {
    const element = defileur.current;
    const message = ancre.current;
    if (!element || !message || actionALEnvoi(modeCourant.current) !== "message-en-haut") return;
    ajusterEspace();
    element.scrollTop = message.offsetTop - 16;
    dernierDefilement.current = element.scrollTop;
    dernierHauteur.current = element.scrollHeight;
  }, [nombreTours, ajusterEspace]);

  // Un appel refusé sur une carte n'est jamais lancé, le flux ne le porte donc pas : il se lit dans
  // les messages, sous la forme que le SDK lui donne à la relecture du fil.
  function appelDe(message: AIMessage, id: string | undefined): AssembledToolCall | undefined {
    if (!id) return undefined;
    const lance = appels.get(id);
    if (lance || !enregistrements?.[id]?.carte) return lance;
    const reponse = stream.messages.find((m) => ToolMessage.isInstance(m) && m.tool_call_id === id);
    return seedToolCallsFromMessages([], reponse ? [message, reponse] : [message]).find(
      (appel) => appel.callId === id,
    );
  }

  // Spec 109 : un appel dont la carte existe n'est plus montré comme étape. Il reste dans
  // `etapesParTour` : un refus d'avant lui est corrigé.
  const affichages = stream.values?.affichages;
  const sansCarte = (id: string) => affichages?.[id] === undefined;

  // Étapes de chaque tour, dans l'ordre : un tour fini les replie sous un seul résumé, posé à
  // la première réponse qui porte des étapes.
  // Spec 74 : les messages d'outil du fil par id d'appel, pour l'`artifact` des avertissements.
  const messagesOutil = messagesOutilDuFil(stream.messages, stream.values?.avertissements_outils);
  const etapesParTour = new Map<number, AssembledToolCall[]>();
  const premiereAvecEtapes = new Map<number, number>();
  stream.messages.forEach((message, index) => {
    if (!AIMessage.isInstance(message)) return;
    const tour = tours[index] ?? -1;
    for (const appel of message.tool_calls ?? []) {
      const assemble = appelDe(message, appel.id);
      if (!assemble) continue;
      etapesParTour.set(tour, [...(etapesParTour.get(tour) ?? []), assemble]);
      if (!premiereAvecEtapes.has(tour) && sansCarte(assemble.callId)) {
        premiereAvecEtapes.set(tour, index);
      }
    }
  });
  // Spec 83 : raisonnement de chaque tour et somme des durées connues (null s'il en manque une).
  const reflexionParTour = new Map<
    number,
    { texte: string; dureeMs: number | null; enCours: boolean }
  >();
  {
    const messagesParTour = new Map<number, BaseMessage[]>();
    stream.messages.forEach((message, index) => {
      if (!AIMessage.isInstance(message)) return;
      const tour = tours[index] ?? -1;
      const liste = messagesParTour.get(tour) ?? [];
      liste.push(message);
      messagesParTour.set(tour, liste);
    });
    for (const [tour, messages] of messagesParTour) {
      const morceaux: string[] = [];
      let dureeMs: number | null = 0;
      for (const message of messages) {
        const raisonnement = raisonnementDe(message);
        if (raisonnement === "") continue;
        morceaux.push(raisonnement);
        const chrono = message.id ? chronosReflexion.get(message.id) : undefined;
        const duree = chrono?.dureeMs() ?? null;
        if (duree === null) dureeMs = null;
        else if (dureeMs !== null) dureeMs += duree;
      }
      if (morceaux.length > 0) {
        reflexionParTour.set(tour, { texte: morceaux.join("\n\n"), dureeMs, enCours: false });
      }
    }
  }

  // Spec 44 : questions de départ (conversation vide) et suites (après une réponse).
  const propositions = usePropositions(
    projet,
    proposer && aDesSources === true && threadId === null && stream.messages.length === 0,
  );
  const etatVide = etatVideConversation({
    // Tant que le projet n'est pas lu, on ne montre pas l'invitation au dépôt.
    aDesSources: aDesSources ?? true,
    propositions,
    actif: proposer,
  });
  function deposerUneSource() {
    // Le champ fichier est unique et tenu par `DepotFenetre`.
    if (!ouvrirSelecteurDepot()) onOuvrirParametres?.("donnees");
  }
  const supportDuTour = dernierSupport(stream.values);
  const analysesReussies = (etapesParTour.get(nombreTours - 1) ?? []).filter(
    (appel) => litUneAnalyse(appel.name) && etapeDeAppel(appel).etat === "reussi",
  );
  const suites =
    tourEnCours || edition || stream.messages.length === 0
      ? []
      : suitesDuTour({
          enCours: tourEnCours,
          // Un brouillon les masque sans rendre leur place (`SuitesTour`) : la réponse lue ne bouge pas.
          saisie: "",
          actif: proposer,
          ...etatDesEtapes(
            (etapesParTour.get(nombreTours - 1) ?? []).map((appel) =>
              etapeDeAppel(appel, messagesOutil.get(appel.callId)),
            ),
            // Spec 74 : la confiance du support décide, pas les consignes au modèle.
            supportDuTour?.confiance === "a_verifier",
          ),
          certifiee: analysesReussies.every((appel) =>
            estCertifiee(certifiees ?? [], analyseDeAppel(appel) ?? ""),
          ),
        }).filter((suite) => raisonBloquee === null || suite.action !== "reessayer");
  function ouvrirSuite(action: ActionPanneau) {
    if (action === "certifier") onOuvrirParametres?.("requetes-certifiees");
    else if (action === "reessayer") reposerQuestion();
    else if (action === "voir_avertissement") {
      const titres = [...(defileur.current?.querySelectorAll("p") ?? [])].filter(
        (p) => p.textContent?.trim() === "À vérifier",
      );
      titres[titres.length - 1]?.scrollIntoView({ block: "center" });
    } else {
      // Le support du tour s'ouvre (après confirmation d'une édition en cours) et exécute l'action.
      const demande = ACTIONS_SUPPORT[action];
      if (demande) onActionSupport?.(demande, supportDuTour ?? null);
      else if (supportDuTour) onOuvrirSupport(supportDuTour);
    }
  }

  // « Ouvrir » un support composé : le n-ième `composer_support` réussi du fil a produit le
  // n-ième support de la clé d'état `artefacts` (un par appel).
  const supportParAppel = useMemo(() => {
    const carte = new Map<string, Artefact>();
    let rang = 0;
    for (const appel of stream.toolCalls) {
      if (appel.name !== "composer_support" || etapeDeAppel(appel).etat !== "reussi") continue;
      const support = artefacts?.[rang];
      if (support) carte.set(appel.callId, support);
      rang += 1;
    }
    return carte;
  }, [stream.toolCalls, artefacts]);
  const ouvrirProduit = useCallback(
    (appelId: string) => {
      const support = supportParAppel.get(appelId);
      const tableau = tableaux?.[appelId];
      if (support) onOuvrirSupport(support);
      else if (tableau) onOuvrirTableau?.(tableau);
    },
    [supportParAppel, onOuvrirSupport, tableaux, onOuvrirTableau],
  );

  // État du tour : attente avant le premier morceau, statut différé, région `aria-live` à part.
  const dernierMessage = stream.messages[stream.messages.length - 1];
  // Spec 83 : le chronomètre de réflexion suit le dernier message du modèle pendant le flux.
  useEffect(() => {
    if (!stream.isLoading || !dernierMessage || !AIMessage.isInstance(dernierMessage)) return;
    const id = dernierMessage.id;
    if (!id) return;
    let chrono = chronosReflexion.get(id);
    if (!chrono) {
      chrono = creerChronoReflexion();
      chronosReflexion.set(id, chrono);
    }
    const avant = chrono.dureeMs();
    chrono.morceau(dernierMessage, Date.now());
    if (avant === null && chrono.dureeMs() !== null) {
      const minuteur = window.setTimeout(() => setVersionReflexion((n) => n + 1), 0);
      return () => window.clearTimeout(minuteur);
    }
  }, [dernierMessage, stream.isLoading, chronosReflexion]);
  const ecrit =
    dernierMessage !== undefined &&
    AIMessage.isInstance(dernierMessage) &&
    (texteBrutMessage(dernierMessage) !== "" ||
      raisonnementDe(dernierMessage) !== "" ||
      appelsEnPreparation(dernierMessage, stream.toolCalls).length > 0);
  const aDesAppels =
    AIMessage.isInstance(dernierMessage) && (dernierMessage.tool_calls?.length ?? 0) > 0;
  const premierMorceauRecu =
    dernierMessage !== undefined &&
    !HumanMessage.isInstance(dernierMessage) &&
    // Un premier morceau vide ne montre rien : l'attente continue.
    (ecrit || aDesAppels || !HumanMessage.isInstance(stream.messages[stream.messages.length - 2]));
  // Un tour pas encore suivi : la dernière réponse affichée est celle du tour d'avant.
  const attente = textesAttente({
    enCours: occupe,
    premierMorceauRecu: premierMorceauRecu && !tourNonSuivi,
  });
  const appelEnCours = [...stream.toolCalls].reverse().find((a) => a.status === "running");
  const silence = useStatutDiffere(
    silenceDuTour({
      enCours: tourEnCours,
      premierMorceauRecu,
      outilEnCours: appelEnCours !== undefined,
      // Un message dont les appels sont finis ne montre plus rien de neuf.
      ecrit: ecrit && !aDesAppels,
    }),
  );
  const statutVisible = useStatutDiffere(
    appelEnCours?.name === "interroger"
      ? "Requête en cours"
      : appelEnCours?.name === "relire"
        ? "Relecture d'une analyse"
        : appelEnCours?.name === "afficher"
          ? "Affichage en cours"
          : appelEnCours?.name === "composer_support"
            ? "Composition du support"
            : appelEnCours?.name === OUTIL_TABLEAU
              ? "Composition du tableau de bord"
              : null,
  );
  const etatVisible = attente ?? statutVisible ?? silence;
  const annonce = useAnnonce({
    enCours: tourEnCours,
    statut: statutVisible,
    validation: validation !== null,
    erreur: erreurClassee !== null,
    arrete,
  });

  const derniereQuestionTexte = derniereQuestion(stream.messages);
  usePontChat(
    useMemo(
      () => ({
        tourEnCours,
        fileNonVide:
          file.length > 0 &&
          !validationEnAttente &&
          raisonBloquee === null &&
          (arrete || erreurBloquante),
        aDernierMessage: derniereQuestionTexte !== null,
      }),
      [
        tourEnCours,
        file.length,
        validationEnAttente,
        raisonBloquee,
        arrete,
        erreurBloquante,
        derniereQuestionTexte,
      ],
    ),
    {
      arreter: () => {
        void arreter();
        focaliserSaisie({ siLibre: true });
      },
      envoyerFile: () => {
        envoyerLaFile();
        focaliserSaisie({ siLibre: true });
      },
      // Comme la flèche haut : jamais par-dessus un texte.
      reprendreDernier: () => {
        if (derniereQuestionTexte === null) return;
        if (draft === "") setDraft(derniereQuestionTexte);
        else
          setAvisSaisie("La saisie contient déjà un texte : le dernier message n'est pas repris.");
        focaliserSaisie();
      },
      basculerEtapes: () => setAffichage(etatLocal().affichageEtapes),
      insererSkill: (nom) => {
        setDraft(appliquerPuceSkill(draft, nom));
        focaliserSaisie();
      },
      // Deux fois la même demande n'en font qu'une.
      preparerMessage: (texte, remplace) => {
        // Envoyée avec une modification, la demande remplacerait la suite du fil.
        if (modificationOuverte.current) {
          setAvisSaisie(
            "Tu modifies un message : envoie ou annule la modification, puis recommence ta demande.",
          );
          focaliserSaisie();
          return;
        }
        const reste = remplace ? draft.replace(remplace, "") : draft;
        if (!draft.startsWith(texte)) setDraft(devantBrouillon(texte, reste));
        focaliserSaisie();
      },
    },
  );

  async function decider(decision: Decision) {
    // Une décision par demande affichée : la bibliothèque refuse un compte différent.
    const demandes = validation?.demandes.length ?? 1;
    // Le motif du refus se lit dans l'étape et va au modèle : il remplace la consigne en anglais de la
    // bibliothèque, ne pas relancer compris.
    const choix =
      decision === "reject"
        ? {
            type: decision,
            message:
              "Refusé par l'utilisateur : l'action n'est pas faite. Ne la relance pas, sauf s'il le demande.",
          }
        : { type: decision };
    const resume = { decisions: Array.from({ length: demandes }, () => choix) };
    decisionPrise.current = true;
    if (decision === "approve" && ecritureEnAttente) memoireARelire.current = true;
    // Spec 83 : le chronomètre de la ligne d'état repart à la reprise du tour.
    setDebutTour(Date.now());
    // `respond` rend la main dès la reprise lancée : la mémoire est relue à la fin du tour.
    await stream.respond(resume, interruption?.id ? { interruptId: interruption.id } : undefined);
  }

  // Interruption que l'interface ne sait pas afficher (spec 22) : on la rejette, comme un refus
  // de la carte de validation, pour que l'agent finisse son tour. La saisie revient dès le clic
  // (`abandonnee`), même si le serveur refuse cette reprise.
  async function abandonner() {
    const cle = cleInterruption;
    const demandes = nombreDemandes(interruption?.value ?? interruption);
    const resume = {
      decisions: Array.from({ length: demandes }, () => ({
        type: "reject",
        message: "L'utilisateur a abandonné ce tour : l'action n'est pas faite, ne la relance pas.",
      })),
    };
    setAbandon({ pour: cle, erreur: null });
    focaliserSaisie();
    // Spec 83 : le chronomètre de la ligne d'état repart à la reprise du tour.
    setDebutTour(Date.now());
    try {
      await stream.respond(resume, interruption?.id ? { interruptId: interruption.id } : undefined);
    } catch (e) {
      setAbandon({ pour: cle, erreur: messageErreur(e) });
    }
  }

  const aPieces = edition
    ? edition.pieces.length > 0
    : pieces.puces.some((p) => p.destination !== "refuse");

  return (
    <section
      aria-label="Conversation"
      onWheel={surMolette}
      // Une piste bornée : la barre de saisie n'élargit pas la colonne quand un support est ouvert.
      className="grid h-full grid-cols-1 grid-rows-[auto_1fr_auto]"
    >
      <div className="@container">
        <header
          className={classes(
            "flex items-center gap-2 border-b border-hairline px-4 py-2",
            reserverBouton && "pl-12",
          )}
        >
          <h1 className="min-w-0 flex-1 truncate text-body-sm-strong text-ink">
            {nomProjet ?? "Conversation"}
          </h1>
          {projetArchive && onDesarchiverProjet ? (
            <>
              <span className="text-caption text-mute">Archivé</span>
              <Button type="button" variant="ghost" size="sm" onClick={onDesarchiverProjet}>
                Désarchiver
              </Button>
            </>
          ) : null}
          <EnTeteCout usage={stream.values?.usage} sensible={projetSensible} />
          {boutonNouvelle ? (
            <Infobulle libelle="Nouvelle conversation" raccourci="Mod+N">
              <Button type="button" variant="ghost" size="sm" onClick={onNouvelleConversation}>
                <MessageSquarePlus aria-hidden />
                Nouvelle conversation
              </Button>
            </Infobulle>
          ) : null}
        </header>
        <LiensRelais fil={threadId} fils={fils} onOuvrir={onOuvrirFil} />
      </div>

      <div className="relative min-h-0">
        {/* Région vivante à part : seuls les changements d'état sont annoncés, pas chaque morceau. */}
        <div role="status" aria-live="polite" aria-atomic className="sr-only">
          <span key={annonce.n}>{annonce.texte}</span>
          <span key={`locale-${annonceLocale.n}`}>{annonceLocale.texte}</span>
        </div>
        <div
          ref={defileur}
          onScroll={(event) => surDefilement(event.currentTarget)}
          className="relative h-full overflow-y-auto overscroll-contain"
        >
          <ol
            ref={liste}
            aria-label="Messages"
            // Une seule piste bornée (spec 63) : un contenu insécable n'élargit pas la colonne.
            className="mx-auto grid w-full max-w-2xl grid-cols-1 content-start gap-4 p-4"
          >
            {/* Ni pendant la lecture d'un fil, ni entre l'envoi et le premier message : l'invitation
                passerait à l'écran le temps d'une image. */}
            {stream.messages.length === 0 &&
            !occupe &&
            !(threadId !== null && stream.isThreadLoading) ? (
              <EtatVideConversation
                etat={etatVide}
                onChoisir={(texte) => {
                  clicProposition({ texte }, { definirSaisie: setDraft });
                  focaliserSaisie();
                }}
                onDeposer={deposerUneSource}
              />
            ) : null}
            {stream.messages.map((message, index) => {
              const key = message.id ?? index;
              const arret = lignesArret(message);
              const lignesModele = changementsModele
                .filter((c) => c.apres === index)
                .map((c, rang) => (
                  <li key={`modele-${index}-${rang}`} className="text-caption text-mute">
                    {c.texte}
                  </li>
                ));
              if (HumanMessage.isInstance(message)) {
                const bulle = (
                  <BulleUtilisateur
                    key={key}
                    id={message.id}
                    texte={message.text}
                    pieces={lirePieces(message)}
                    estAbsente={pieces.estAbsente}
                    reference={index === dernierHumain ? ancre : undefined}
                    modifiable={modifiable}
                    enModification={edition?.edition.messageId === message.id}
                    onModifier={modifierMessage}
                  />
                );
                // Spec 23 : nouvel agent, nouveau modèle ou nouveaux outils, le cache est perdu.
                const suite = agentChange(tours[index] ?? -1, agentsParTour)
                  ? [
                      <li key={`${key}-agent-change`} className="text-caption text-mute">
                        Agent changé : le cache du fil repart de zéro.
                      </li>,
                      bulle,
                    ]
                  : [bulle];
                return [...lignesModele, ...suite, ...arret];
              }
              if (AIMessage.isInstance(message)) {
                const tour = tours[index] ?? -1;
                // Tour fini : un seul résumé pour tout le tour, posé à la première réponse qui a des
                // étapes ; les autres réponses du tour n'en montrent pas.
                const tourFini = !stream.isLoading || tour < nombreTours - 1;
                const replie = tourFini && affichage === "resumer";
                const etapes = (
                  replie
                    ? premiereAvecEtapes.get(tour) === index
                      ? (etapesParTour.get(tour) ?? [])
                      : []
                    : (message.tool_calls ?? [])
                        .map((appel) => appelDe(message, appel.id))
                        .filter((appel): appel is AssembledToolCall => appel !== undefined)
                ).filter((appel) => sansCarte(appel.callId));
                // Les cartes restent au message qui porte l'appel, même quand les étapes se replient.
                const cartes = (message.tool_calls ?? []).flatMap(({ id }) => {
                  const carte = id ? affichages?.[id] : undefined;
                  return carte ? [{ id, ...carte }] : [];
                });
                const texteMessage = texteBrutMessage(message);
                const reponseFinale =
                  tourFini && !(message.tool_calls && message.tool_calls.length > 0);
                // Spec 83 : appels en préparation du message en cours de flux.
                const enPreparation =
                  !tourFini && message === dernierMessage
                    ? appelsEnPreparation(message, stream.toolCalls).filter((a) => sansCarte(a.id))
                    : [];
                // Spec 83 : bloc « Réflexion » pendant le tour ; en tour fini, une seule ligne par
                // tour, dans la réponse finale.
                const raisonnement = raisonnementDe(message);
                const reflexion = tourFini
                  ? reponseFinale
                    ? reflexionParTour.get(tour)
                    : undefined
                  : raisonnement === ""
                    ? undefined
                    : {
                        texte: raisonnement,
                        dureeMs: message.id
                          ? (chronosReflexion.get(message.id)?.dureeMs() ?? null)
                          : null,
                        enCours: message === dernierMessage && reflexionEnCours(message),
                      };
                if (
                  !texteMessage &&
                  etapes.length === 0 &&
                  cartes.length === 0 &&
                  !reflexion &&
                  enPreparation.length === 0
                ) {
                  return arret.length > 0 ? arret : null;
                }
                const chiffresMessage = chiffresDuMessage(
                  stream.values?.chiffres_du_tour,
                  message.id,
                );
                const estAncien = index === indiceNoteAnciens;
                const nomAgent = agentDeReponse(
                  tours[index] ?? -1,
                  nombreTours,
                  agentsParTour,
                  stream.values?.agent_utilisateur,
                );
                const reponse = (
                  <li key={key} className="grid grid-cols-1 gap-2">
                    {nomAgent ? <p className="text-caption text-mute">Agent : {nomAgent}</p> : null}
                    {message === derniereReponse &&
                    lus.length > 0 &&
                    reponseDuDernierTour(tours[index] ?? -1, nombreTours) ? (
                      <DocumentsCharges
                        documents={lus}
                        onOuvrirConnaissances={
                          onOuvrirParametres
                            ? () => onOuvrirParametres(LIENS_DIRECTS.documentLu)
                            : undefined
                        }
                      />
                    ) : null}
                    {reflexion ? (
                      <BlocReflexion
                        texte={reflexion.texte}
                        enCours={reflexion.enCours}
                        dureeMs={reflexion.dureeMs}
                      />
                    ) : null}
                    {texteMessage ? (
                      // Seule la réponse en cours est rendue par blocs ; les autres sont mémoïsées.
                      stream.isLoading && message === dernierMessage ? (
                        <ReponseEnCours texte={texteMessage} />
                      ) : (
                        <Markdown chiffres={chiffresMessage} onOuvrirPreuve={ouvrirPreuve}>
                          {texteMessage}
                        </Markdown>
                      )
                    ) : null}
                    {reponseFinale && texteMessage ? (
                      <PiedReponse
                        projet={projet}
                        obtenirFil={obtenirFil}
                        idMessage={message.id}
                        texte={texteMessage}
                        chiffresDuTour={stream.values?.chiffres_du_tour}
                        estAncien={estAncien}
                      />
                    ) : null}
                    {index === indiceDetail && detailDuTour ? (
                      <LienDetailTour
                        projet={projet}
                        detail={detailDuTour}
                        conversation={
                          tokens
                            ? texteBudgetFil({
                                usage: usageFil,
                                budgetCout: budgetCoutFil,
                                tokens,
                                budgetTokens: budget,
                                tailleContexte: stream.values?.taille_contexte,
                                tokensCache,
                              })
                            : undefined
                        }
                        contexteTour={stream.values?.contexte_tour}
                      />
                    ) : null}
                    {etapes.length > 0 || enPreparation.length > 0 ? (
                      <EtapesTour
                        appels={etapes}
                        appelsDuTour={etapesParTour.get(tour)}
                        enPreparation={enPreparation}
                        tourFini={tourFini}
                        affichage={affichage}
                        memoireEnAttente={ecritureEnAttente}
                        projet={projet}
                        enregistrements={enregistrements}
                        onRetire={onMemoire}
                        annules={annules}
                        question={questions[tour]}
                        certifiees={certifiees}
                        onCertificationChange={onMemoire}
                        onOuvrir={ouvrirProduit}
                        tableaux={tableaux}
                        messagesOutil={messagesOutil}
                        elagues={stream.values?.elagues}
                      />
                    ) : null}
                    {cartes.length > 0 ? (
                      <div className="grid grid-cols-1 gap-4">
                        {cartes.map((carte) => (
                          <Affichage
                            key={carte.id}
                            projet={projet}
                            affichage={carte.affichage}
                            analyse={carte.analyse}
                            forme={carte.forme}
                            lignes={carte.lignes}
                          />
                        ))}
                      </div>
                    ) : null}
                  </li>
                );
                return arret.length > 0 ? [reponse, ...arret] : reponse;
              }
              return [...lignesModele, ...arret];
            })}
            {changementsModele
              .filter((c) => c.apres >= stream.messages.length)
              .map((c, rang) => (
                <li key={`modele-fin-${rang}`} className="text-caption text-mute">
                  {c.texte}
                </li>
              ))}
            {suites.length > 0 && !validation ? (
              <SuitesTour
                suites={suites}
                masquees={draft !== ""}
                onChoisir={(suite) => {
                  clicSuite(suite, { definirSaisie: setDraft, ouvrir: ouvrirSuite });
                  // Le bouton cliqué s'en va : les autres suites ouvrent un panneau, qui a le focus.
                  if (suite.action === "faire_support" || suite.action === "reessayer") {
                    focaliserSaisie();
                  }
                }}
              />
            ) : null}
            {validation ? (
              <CarteValidation
                // Une nouvelle interruption remonte la carte : elle reprend le focus.
                key={interruption?.id ?? "validation"}
                validation={validation}
                enregistrements={entreesDeCarte()}
                onDecider={decider}
              />
            ) : null}
            {interruption && !validation ? (
              <li
                role="alert"
                className="grid justify-items-start gap-2 text-body-sm text-error-deep"
              >
                {abandonnee ? (
                  <span>
                    Tour abandonné.
                    {abandon?.erreur
                      ? ` La reprise a échoué (${abandon.erreur}) : si ton prochain message échoue aussi, ouvre une nouvelle conversation.`
                      : ""}
                  </span>
                ) : (
                  <>
                    <span>
                      L'agent attend une validation que cette interface ne sait pas afficher.
                    </span>
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => void abandonner()}
                    >
                      Abandonner ce tour
                    </Button>
                  </>
                )}
              </li>
            ) : null}
            {etatVisible !== null ? (
              // Pas une région vivante : l'état est annoncé par la région `status` plus haut.
              <li className="flex items-center gap-2 text-body-sm text-mute">
                <span
                  aria-hidden
                  className="size-1.5 animate-pulse rounded-full bg-mute motion-reduce:animate-none"
                />
                {debutTour !== null ? (
                  <LigneEtat texte={etatVisible} debut={debutTour} />
                ) : (
                  etatVisible
                )}
              </li>
            ) : null}
            {/* Depuis le premier envoi, juste la place qu'il faut sous le dernier tour pour garder
                son message en haut de la vue (hauteur posée par `ajusterEspace`). */}
            {espaceVisible ? <li ref={espace} aria-hidden /> : null}
          </ol>
        </div>
        {boutonAllerEnBas(mode) || (mode === "ancrer" && deborde) ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={allerEnBas}
            // Spec 67 : apparaît en fondu et échelle de 0,95 depuis son bord bas ; disparaît net.
            className="absolute bottom-3 left-1/2 origin-bottom -translate-x-1/2 animate-in bg-canvas shadow-level-3 duration-150 ease-out fade-in-0 zoom-in-95 motion-reduce:animate-none"
          >
            <ArrowDown aria-hidden />
            Aller en bas
          </Button>
        ) : null}
      </div>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          envoyer();
        }}
        className="mx-auto grid w-full max-w-2xl grid-cols-1 gap-2 p-4 pt-2"
      >
        {(erreurFil ?? refusFile) ? (
          <p role="alert" className="text-body-sm text-error-deep">
            {erreurFil ?? refusFile}
          </p>
        ) : null}
        {pieces.avis ? (
          <p role="status" className="text-body-sm text-error-deep">
            {pieces.avis}
          </p>
        ) : null}
        {avisSaisie ? (
          <p role="status" className="text-body-sm text-mute">
            {avisSaisie}
          </p>
        ) : null}
        {agentDisparu !== null ? (
          <p role="status" className="text-body-sm text-mute">
            L'agent « {agentDisparu} » n'existe plus : le prochain message part avec l'analyste par
            défaut.
          </p>
        ) : null}
        {affichageErr && erreurClassee ? (
          <div role="alert" className="grid gap-1.5 text-body-sm text-error-deep">
            <p>{affichageErr.phrase}</p>
            {affichageErr.detail ? (
              <p className="text-caption break-words text-mute">{affichageErr.detail}</p>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              {affichageErr.reessayer ? (
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={raisonBloquee !== null}
                  onClick={() => {
                    reessayer();
                    focaliserSaisie();
                  }}
                >
                  Réessayer
                </Button>
              ) : null}
              {affichageErr.lienCles && onOuvrirParametres ? (
                <button
                  type="button"
                  onClick={() => onOuvrirParametres(LIENS_DIRECTS.cleAbsente)}
                  className={lienRubrique}
                >
                  Voir les clés
                </button>
              ) : null}
              {affichageErr.lienParametres && onOuvrirParametres ? (
                <button
                  type="button"
                  onClick={() => {
                    const rubrique = affichageErr.lienParametres;
                    if (rubrique) onOuvrirParametres(rubrique);
                  }}
                  className={lienRubrique}
                >
                  Ouvrir Paramètres, Général
                </button>
              ) : null}
            </div>
          </div>
        ) : null}
        {bandeau ? (
          <BandeauRelais
            motif={bandeau.motif}
            relais={relais}
            tourEnCours={tourEnCours}
            suite={suiteDuFil}
            onPoursuivre={() => (avantRelais ?? ((action) => action()))(() => void poursuivre())}
            onOuvrirSuite={(fil) => onOuvrirFil?.(fil)}
          />
        ) : null}
        {edition ? (
          <BandeauModification edition={edition.edition} onAnnuler={annulerEdition} />
        ) : null}
        <FileMessages
          file={file}
          enEdition={fileEnEdition}
          onEdition={(id) => {
            setFileEnEdition(id);
            if (id !== null) return;
            setFile(sansVides);
            focaliserSaisie();
          }}
          onModifier={(index, texte) => setFile((f) => modifierDansLaFile(f, index, texte))}
          onSupprimer={(index) => {
            setFile((f) => supprimerDeLaFile(f, index));
            focaliserSaisie();
          }}
          depot={({ id, puces }) =>
            id && puces ? (
              <DepotEnFile
                projet={projet}
                puces={puces}
                actif={id === file[0]?.id && !envoiEnRoute}
                sourcesLiees={sourcesLiees}
                onDepose={onSourceAjoutee}
                onPret={(jointes) => depotFini(id, jointes)}
                onGeste={focaliserSaisie}
              />
            ) : null
          }
        />
        {file.length > 0 && !occupe && !validationEnAttente && (arrete || erreurBloquante) ? (
          <div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              // Le premier message, en cours de modification ou de dépôt, retient la file.
              disabled={
                raisonBloquee !== null ||
                file[0]?.id === fileEnEdition ||
                file[0]?.puces !== undefined
              }
              onClick={() => {
                envoyerLaFile();
                focaliserSaisie();
              }}
            >
              Envoyer la file
            </Button>
          </div>
        ) : null}
        <AvertissementAucunLocal
          catalogue={catalogueModeles}
          sensible={projetSensible}
          onOuvrirParametres={onOuvrirParametres}
        />
        {raisonBloquee !== null ? (
          <ChoixModeleDefaut
            catalogue={catalogueModeles}
            sensible={projetSensible}
            onChoisi={() => {
              rafraichirCatalogue();
              focaliserSaisie({ siLibre: true });
            }}
            onOuvrirParametres={onOuvrirParametres}
          />
        ) : null}
        <PuceSkill
          projet={projet}
          decision={stream.values?.decisions_du_tour?.skill}
          skillCourant={stream.values?.skill}
          saisie={draft}
          disabled={saisieBloquee}
          parametresOuverts={parametresOuverts}
          onInserer={(texte) => {
            setDraft(texte);
            focaliserSaisie();
          }}
        />
        {/* Spec 61 : un seul cadre pour le champ et la barre d'actions. L'anneau de focus suit le champ. */}
        <div
          // Un clic dans le cadre, hors champ et hors contrôles, donne le focus au champ. Les menus
          // (portails) remontent aussi ici : le test du DOM les écarte.
          onMouseDown={(event) => {
            const cible = event.target as HTMLElement;
            if (!event.currentTarget.contains(cible)) return;
            if (cible.closest("textarea, button, a, input, select, [role=menu], [role=listbox]")) {
              return;
            }
            event.preventDefault();
            event.currentTarget.querySelector("textarea")?.focus();
          }}
          className="rounded-md border border-input bg-canvas transition-colors has-[textarea:focus-visible]:border-ring has-[textarea:focus-visible]:ring-3 has-[textarea:focus-visible]:ring-ring/50 motion-reduce:transition-none dark:bg-input/30"
        >
          {edition ? (
            <ListePieces pieces={edition.pieces} className="px-3 pt-3" />
          ) : (
            <PucesPieces
              puces={pieces.puces}
              sourcesLiees={sourcesLiees}
              onRetirer={(cle) => {
                pieces.retirer(cle);
                focaliserSaisie();
              }}
              onFeuille={pieces.choisirFeuille}
            />
          )}
          <SaisieMessage
            aPieces={aPieces}
            onJoindre={joindre}
            // Le texte envoyé est celui de l'écran au clic : il ne change pas pendant le dépôt.
            lectureSeule={pieces.occupe}
            value={draft}
            onChange={setDraft}
            documents={documents}
            skills={skills}
            disabled={saisieBloquee}
            placeholder={saisieBloquee ? "Réponds à la validation ci-dessus" : "Écris un message"}
            onOuvrirParametres={onOuvrirParametres}
            dernierEnvoye={derniereQuestion(stream.messages)}
            onEnvoyer={envoyer}
            raisonBloquee={raisonBloquee}
            projet={projet}
            onSourceCollage={onSourceAjoutee}
          />
          <div className="flex items-center gap-2 px-2 pb-2">
            <div className="flex min-w-0 flex-1 items-center gap-0.5">
              <BoutonJoindre onJoindre={joindre} disabled={saisieBloquee || edition !== null} />
              {agents.length > 0 ? (
                <Select
                  value={agentChoisi ?? SANS_AGENT}
                  onValueChange={(v) => setAgent(v === SANS_AGENT ? null : v)}
                  onOpenChange={(ouvert) => {
                    if (ouvert) relireAgents();
                  }}
                >
                  <Infobulle libelle={`Agent : ${agentChoisi ?? "Analyste par défaut"}`}>
                    <SelectTrigger
                      size="sm"
                      aria-label={`Agent : ${agentChoisi ?? "Analyste par défaut"}`}
                      className={classes(
                        declencheurBarre,
                        "max-w-48",
                        selecteurSousSaisie && "[&>svg]:hidden",
                      )}
                    >
                      <SelectValue>
                        <Bot aria-hidden className="size-4 shrink-0" />
                        {selecteurSousSaisie ? null : (
                          <span className="truncate">{agentChoisi ?? "Analyste par défaut"}</span>
                        )}
                      </SelectValue>
                    </SelectTrigger>
                  </Infobulle>
                  <SelectContent>
                    <SelectItem value={SANS_AGENT}>Analyste par défaut</SelectItem>
                    {agents.map((a) => (
                      <SelectItem key={a.nom} value={a.nom}>
                        {a.nom}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : null}
              <SelecteurModele
                catalogue={catalogueModeles}
                sensible={projetSensible}
                modeleAgent={modeleAgent}
                modeleFil={modeleFil}
                modeleProjet={modeleProjet}
                nombreMessages={messagesPourConfirmation(
                  threadId !== null,
                  stream.isThreadLoading || !etatLu,
                  stream.messages.length,
                )}
                filNonLu={!modeleConnu}
                disabled={saisieBloquee}
                compact={selecteurSousSaisie}
                onChoisir={(id, ligne) =>
                  choisirModele(id, ligne, stream.messages.length, humainsRecus)
                }
                onOuvrir={() => rafraichirCatalogue()}
                onOuvrirParametres={onOuvrirParametres}
                nomAgent={agentChoisi}
              />
              <SelecteurReflexion
                niveaux={
                  // Spec 94 : pas les niveaux de la valeur de repli quand rien n'est choisi.
                  aucunModeleLocal ||
                  (retenu?.origine === "defaut" && defautAChoisir(catalogueModeles))
                    ? []
                    : niveauxModele
                }
                defaut={entreeRetenue?.reflexion_defaut ?? null}
                defautHarnais={catalogueModeles?.niveau_raisonnement || null}
                courant={niveauReflexion}
                niveauAgent={niveauAgent}
                filNonLu={catalogueModeles !== null && retenu === null}
                compact={selecteurSousSaisie}
                disabled={saisieBloquee}
                onChoisir={choisirReflexion}
              />
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <BoutonEnvoi
                aPieces={aPieces}
                valeur={draft}
                saisieBloquee={saisieBloquee}
                // `tourEnCours` couvre aussi l'instant entre l'envoi et le début du flux : le
                // bouton passe à « Arrêter » sans être désactivé entre-temps (le focus reste).
                tourEnCours={tourEnCours}
                onArreter={() => void arreter()}
                raisonBloquee={raisonBloquee}
              />
            </div>
          </div>
        </div>
        <AideSaisie visible={draft === "" && !saisieBloquee} />
      </form>
      <PreuveNombre
        projet={projet}
        preuve={preuveOuverte}
        onFermer={() => setPreuveOuverte(null)}
        retourFocus={retourFocusPreuve}
        repliFocus={defileur}
      />
    </section>
  );
}
