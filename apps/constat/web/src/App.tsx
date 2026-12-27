import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { PanelLeftOpen } from "lucide-react";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Infobulle } from "@/components/Infobulle";
import { useRetourFocus } from "@/components/useRetourFocus";
import { Chat } from "@/features/chat/Chat";
import type { Artefact, TableauDuFil } from "@/features/chat/types";
import { useConversations } from "@/features/conversations/useConversations";
import { PilotagePalette } from "@/features/palette/PilotagePalette";
import { lireActionsChat } from "@/features/palette/pontChat";
import { Parametres } from "@/features/parametres/Parametres";
import {
  rubriqueOuverte,
  type CibleParametres,
  type OuvrirParametres,
} from "@/features/parametres/rubriques";
import { DepotFenetre } from "@/features/depot/DepotFenetre";
import { joindreAuMessage } from "@/features/depot/pontDepot";
import type { SuiteDepot } from "@/features/projets/accueil";
import { signalerModeleChange } from "@/features/modeleDefaut/useRaisonAssistant";
import { PremierLancement } from "@/features/projets/PremierLancement";
import { BandeIcones } from "@/features/projets/BandeIcones";
import { Barre, type NiveauBarre } from "@/features/projets/Barre";
import { useNbConversations } from "@/features/projets/useNbConversations";
import { useProjets } from "@/features/projets/useProjets";
import { useSourcesLiees } from "@/features/projets/useSourcesLiees";
import {
  ouvertureSupport,
  type ActionDemandee,
  type ActionSupport,
} from "@/features/support/actionDemandee";
import { Support, type CommandesSupport } from "@/features/support/Support";
import {
  CatalogueIndisponible,
  GardeChargement,
} from "@/features/tableaux-de-bord/GardeChargement";
import { TableauDeBord } from "@/features/tableaux-de-bord/TableauDeBord";
import { MESSAGE_TRAME, messageTrame } from "@/features/tableaux-de-bord/trames";
import { signatureDonnees } from "@/features/tableaux-de-bord/useTableauDeBord";
import { etatLocal, modifierEtatLocal } from "@/lib/etatInterface";
import { dernierGesteAuClavier } from "@/lib/modalite";
import { useSortie } from "@/lib/useSortie";
import type { Conversation } from "@/lib/conversations";
import { lireFilOuvert, retenirFilOuvert } from "@/lib/filOuvert";
import type { FicheProjet, FicheSupport } from "@/lib/projets";
import {
  basculerBarreManuellement,
  calculerMiseEnPage,
  choixBarreApresRedimensionnement,
  LARGEUR_PANNEAU_DEFAUT,
  LARGEUR_PANNEAU_MIN,
  type ChoixBarre,
} from "@/lib/miseEnPage";
import { classes, focusRing } from "@/lib/ui";
import { echapReplieBarre, evenementDePortail } from "@/lib/dialogues";
import { DIAPORAMA, focaliserLigne, type DemandeFocus } from "@/lib/repliFocus";
import { useDernier } from "@/lib/useDernier";
import { useLargeurFenetre } from "@/lib/useLargeurFenetre";

const CatalogueTrames = lazy(() => import("@/features/tableaux-de-bord/CatalogueTrames"));

interface SupportOuvert {
  fiche: FicheSupport;
  version: number;
  /** Support composé pendant une édition de celui-ci : annoncé, il ne le remplace pas. */
  nouveau?: FicheSupport;
}

/**
 * Ce qui a ouvert le tableau : un geste, le tour qui vient de l'écrire (le projet pas encore relu
 * l'ignore), ou sa conversation rouverte.
 */
type TableauOuvert = TableauDuFil & { par: "geste" | "tour" | "fil" };

/** Ce que montre le panneau de droite (spec 112 : un support ou un tableau de bord). */
type PanneauOuvert = { projet: string } & (
  ({ nature: "support" } & SupportOuvert) | ({ nature: "tableau" } & TableauDuFil)
);

export default function App() {
  const {
    projets,
    tous: tousLesProjets,
    projetId,
    ouvert,
    erreur,
    choisir,
    rafraichir,
    relireListe,
    reprendre: reprendreProjets,
    creer,
    adopter,
    renommer: renommerProjet,
    definirEtat: definirEtatProjet,
    supprimer: supprimerProjetListe,
  } = useProjets();
  // Reste d'un dépôt sur l'accueil (spec 45), lié à son projet : il ne vaut que pour lui, un projet
  // créé ou ouvert par une autre voie ne le montre donc pas.
  const [suite, setSuite] = useState<(SuiteDepot & { projet: string }) | null>(null);
  const suiteOuverte = suite && suite.projet === projetId ? suite : null;
  const avis = suiteOuverte?.avis ?? null;
  // Nom d'un projet créé alors qu'un autre a été ouvert entre-temps : annoncé, pas ouvert.
  const [projetCree, setProjetCree] = useState<string | null>(null);
  // Un rejeu ou une restauration a fini après un changement de projet.
  const [publieAilleurs, setPublieAilleurs] = useState<{
    projet: string | null;
    fiche: FicheSupport;
  } | null>(null);
  // `cle` remonte le composant Chat ; `fil` est null tant que la conversation n'a pas de message.
  // Après un rechargement, celle qui était ouverte dans cet onglet revient.
  // `focus` : ouverte par un geste, la saisie prend le focus ; jamais au chargement de la page.
  const [conversation, setConversation] = useState<{
    cle: number;
    fil: string | null;
    focus?: DemandeFocus | null;
  }>(() => ({
    cle: 0,
    fil: projetId ? lireFilOuvert(projetId) : null,
  }));
  useEffect(() => retenirFilOuvert(projetId, conversation.fil), [projetId, conversation.fil]);
  const [supportLu, setSupport] = useState<SupportOuvert | null>(null);
  // Le titre vient du projet relu : un renommage (spec 70) ne change pas la fiche lue à l'ouverture.
  const titreRelu = ouvert?.supports.find((s) => s.support === supportLu?.fiche.support)?.titre;
  const support = useMemo(
    () =>
      supportLu && titreRelu !== undefined && titreRelu !== supportLu.fiche.titre
        ? { ...supportLu, fiche: { ...supportLu.fiche, titre: titreRelu } }
        : supportLu,
    [supportLu, titreRelu],
  );
  // Spec 112 : un support ou un tableau de bord à droite, jamais les deux.
  const [tableauDemande, setTableau] = useState<TableauOuvert | null>(null);
  // Archivé, un tableau est encore dans le projet. Supprimé, l'agent n'en reçoit pas l'id, et il ne
  // rouvre pas le panneau avec sa conversation ; un geste l'ouvre, et le panneau dit ce qui manque.
  const fichesTableaux = ouvert?.tableaux_de_bord;
  const tableauConnu =
    tableauDemande !== null &&
    (tableauDemande.par === "tour" ||
      (ouvert !== null &&
        (!fichesTableaux || fichesTableaux.some((t) => t.tableau === tableauDemande.tableau))));
  const tableau = tableauDemande?.par === "fil" && !tableauConnu ? null : tableauDemande;
  const [agrandi, setAgrandi] = useState(false);
  const montrerSupport = useCallback<typeof setSupport>((suivant) => {
    setTableau(null);
    setAgrandi(false);
    setSupport(suivant);
  }, []);
  // Spec 69 : niveau de la barre. Au lancement, le dernier projet (état d'interface) s'ouvre au
  // niveau 2 ; sans projet, la liste des projets.
  const [niveauBarre, setNiveauBarre] = useState<NiveauBarre>(() => ({
    niveau: projetId ? 2 : 1,
    anime: false,
    focus: false,
  }));
  const allerAuNiveau = useCallback((niveau: 1 | 2, { focus }: { focus: boolean }) => {
    // Animé seulement après un clic : ni le clavier, ni la palette (`focus` faux ou clavier).
    setNiveauBarre({ niveau, anime: focus && !dernierGesteAuClavier(), focus });
  }, []);
  // Saisies non publiées en mode modification (rapportées par `Support`) : fermer le support, ou
  // changer de support, de projet ou de conversation les perdrait, donc on demande d'abord.
  const [editionModifiee, setEditionModifiee] = useState(false);
  // Ouverte, même sans changement : un texte peut être en cours de frappe.
  const [editionOuverte, setEditionOuverte] = useState(false);
  // Lues à la fin d'une attente (création, rejeu) : l'édition a pu s'ouvrir depuis.
  const lireEditionModifiee = useDernier(editionModifiee);
  const lireEditionOuverte = useDernier(editionOuverte);
  const commandesSupport = useRef<CommandesSupport>(null);
  const [sortieEnAttente, setSortieEnAttente] = useState<(() => void) | null>(null);
  const retourFocus = useRetourFocus(DIAPORAMA);
  const avecConfirmationEdition = useCallback(
    (action: () => void) => {
      if (editionModifiee) {
        commandesSupport.current?.oublierPublication();
        setSortieEnAttente(() => action);
      } else action();
    },
    [editionModifiee],
  );
  const ouvrirSupport = useCallback(
    (fiche: FicheSupport) =>
      avecConfirmationEdition(() => montrerSupport({ fiche, version: fiche.version })),
    [avecConfirmationEdition, montrerSupport],
  );
  const fermerSupport = () =>
    avecConfirmationEdition(() => {
      setSupport(null);
      focaliserLigne(support?.fiche.support);
    });
  // Action demandée au support par une suite ou la palette (spec 44, 43) : le panneau l'exécute.
  const [actionSupport, setActionSupport] = useState<ActionDemandee | null>(null);
  const actionSupportTraitee = useCallback(() => setActionSupport(null), []);

  const montrerTableau = useCallback((suivant: TableauOuvert) => {
    setSupport(null);
    setActionSupport(null);
    setTableau(suivant);
  }, []);
  const ouvrirTableau = useCallback(
    (suivant: TableauDuFil) =>
      avecConfirmationEdition(() => montrerTableau({ ...suivant, par: "geste" })),
    [avecConfirmationEdition, montrerTableau],
  );
  const cacherTableau = useCallback(() => {
    setTableau(null);
    setAgrandi(false);
  }, []);
  const fermerTableau = () => {
    cacherTableau();
    focaliserLigne(tableau?.tableau);
  };
  // Archivé ou supprimé, le tableau affiché à la fin de l'attente se ferme ; un autre a pu s'ouvrir.
  const lireTableau = useDernier(tableau?.tableau);
  const retirerTableau = useCallback(
    (id: string) => {
      if (lireTableau() === id) cacherTableau();
    },
    [lireTableau, cacherTableau],
  );
  // Le catalogue des trames reste monté après sa première ouverture, pour l'animation de sortie.
  const [catalogue, setCatalogue] = useState<{ ouvert: boolean; auClavier: boolean } | null>(null);
  const fermerCatalogue = () => setCatalogue((c) => (c ? { ...c, ouvert: false } : c));
  const [parametres, setParametres] = useState(false);
  // Spec 49 : choix manuel de la barre (`⌘\`), tenu jusqu'au changement de palier de la fenêtre.
  // C'est l'état de repli de la spec 43 : `barreRepliee` n'en est plus que le reflet.
  const [choixBarreBrut, setChoixBarre] = useState<ChoixBarre | null>(null);
  const largeurFenetre = useLargeurFenetre();
  const choixBarre = choixBarreApresRedimensionnement(choixBarreBrut, largeurFenetre);
  if (choixBarre !== choixBarreBrut) setChoixBarre(choixBarre);
  // Lien direct (spec 13) : rubrique demandée, remise à null à la fermeture pour qu'un même lien
  // cliqué deux fois rouvre bien sa rubrique.
  const [rubriqueDemandee, setRubriqueDemandee] = useState<string | null>(null);
  // Passage d'un document à montrer dans Connaissances (spec 51), remis à null avec la rubrique.
  const [cibleParametres, setCibleParametres] = useState<CibleParametres | null>(null);
  // Largeur du panneau gardée dans l'état d'interface (spec 09), écrite au changement seulement.
  // Elle est bornée au rendu (`calculerMiseEnPage`), à chaque taille de fenêtre : la valeur gardée
  // reste celle choisie, et revient quand la fenêtre se ré-élargit.
  const [largeurSupport, setLargeurSupport] = useState(
    () => etatLocal().largeurSupport ?? LARGEUR_PANNEAU_DEFAUT,
  );
  const largeurLue = useRef(largeurSupport);
  useEffect(() => {
    if (largeurLue.current === largeurSupport) return;
    largeurLue.current = largeurSupport;
    modifierEtatLocal((etat) => ({ ...etat, largeurSupport }));
  }, [largeurSupport]);
  const roueRef = useRef<HTMLButtonElement>(null);
  const conversations = useConversations(projetId, conversation.fil);
  const { rafraichir: rafraichirConversations } = conversations;
  // Spec 90 : les sources liées à un fichier, vérifiées ici car la barre peut être repliée.
  const sourcesLiees = useSourcesLiees({
    projet: ouvert?.id ?? null,
    aDesLiens: Object.keys(ouvert?.liens ?? {}).length > 0,
    enPause:
      conversations.tours.enCours.length > 0 ||
      conversations.conversations.some((c) => c.enCours === true),
    onActualisees: rafraichir,
  });
  const filArchive =
    conversations.conversations.find((c) => c.id === conversation.fil)?.archive === true;
  // Spec 69 : les comptes de conversations ne sont relus qu'après une création, une suppression,
  // un archivage ou un désarchivage (pas à chaque page chargée ni changement de projet).
  const [versionFils, setVersionFils] = useState(0);
  const filsChanges = useCallback(() => setVersionFils((v) => v + 1), []);
  const nbConversations = useNbConversations(
    useMemo(() => tousLesProjets.map((p) => p.id), [tousLesProjets]),
    versionFils,
  );

  // Spec 70 : archiver la conversation courante ferme sa vue (le support affiché reste), une
  // fois l'archivage enregistré.
  const archiverConversation = useCallback(
    async (c: Conversation) => {
      if (!(await conversations.archiver(c))) return;
      filsChanges();
      setConversation((v) => (v.fil === c.id ? { cle: v.cle + 1, fil: null } : v));
    },
    [conversations, filsChanges],
  );

  // Spec 70 : le support archivé ou supprimé était affiché : sa vue se ferme. Annoncé, son annonce
  // disparaît.
  const retirerSupport = useCallback((id: string) => {
    setSupport((s) => {
      if (s?.fiche.support === id) return null;
      return s?.nouveau?.support === id ? { ...s, nouveau: undefined } : s;
    });
    setActionSupport(null);
  }, []);

  // Spec 67 : ouverts par un raccourci ou la palette, les Paramètres s'ouvrent sans animation.
  const [parametresParRaccourci, setParametresParRaccourci] = useState(false);
  const ouvrirParametres = useCallback<OuvrirParametres>(
    (rubrique, cible) => {
      // Un id inconnu ne compte pas comme lien direct : la fenêtre ouvre alors la rubrique retenue.
      setRubriqueDemandee(rubriqueOuverte(rubrique ?? null, null));
      setCibleParametres(cible ?? null);
      setParametresParRaccourci(false);
      setParametres(true);
      // Spec 92 : l'agent a pu enregistrer un événement, un terme ou une note depuis la dernière
      // lecture ; une rubrique périmée l'effacerait en enregistrant sa liste entière.
      void rafraichir().catch(() => {});
    },
    [rafraichir],
  );
  const ouvrirParametresAuClavier = useCallback<OuvrirParametres>(
    (rubrique, cible) => {
      ouvrirParametres(rubrique, cible);
      setParametresParRaccourci(true);
    },
    [ouvrirParametres],
  );

  const basculerParametres = useCallback((ouverts: boolean) => {
    setParametres(ouverts);
    if (!ouverts) {
      setRubriqueDemandee(null);
      setCibleParametres(null);
      signalerModeleChange();
    }
  }, []);

  /** `focus` : par défaut la saisie le prend ; `null` quand il reste dans la barre. */
  const ouvrirConversation = useCallback(
    (fil: string | null, focus: DemandeFocus | null = {}) => {
      setSupport(null);
      setActionSupport(null);
      cacherTableau();
      setConversation((c) => ({ cle: c.cle + 1, fil, focus }));
    },
    [cacherTableau],
  );

  // Ouvrir un autre fil ferme le support : une édition de support en cours se confirme d'abord.
  const ouvrirFilConfirme = useCallback(
    (fil: string | null) => avecConfirmationEdition(() => ouvrirConversation(fil)),
    [avecConfirmationEdition, ouvrirConversation],
  );

  // Spec 54 : un relais vient de créer un fil neuf ; on l'ouvre et on relit la liste. La
  // confirmation d'une édition de support a eu lieu avant la création (`avantRelais`).
  const ouvrirRelais = useCallback(
    (fil: string) => {
      ouvrirConversation(fil, { siLibre: true });
      rafraichirConversations();
      filsChanges();
    },
    [ouvrirConversation, rafraichirConversations, filsChanges],
  );

  // Une suite ou une commande de la palette demande une action au support. Le support visé
  // (`null` : celui qui est affiché) s'ouvre d'abord, avec confirmation s'il y a une édition à perdre.
  const demanderActionSupport = useCallback(
    (action: ActionSupport, artefact: Artefact | null) => {
      const demander = () => setActionSupport((p) => ({ action, n: (p?.n ?? 0) + 1 }));
      const ouverture = ouvertureSupport(
        support ? { support: support.fiche.support, version: support.version } : null,
        artefact ? { support: artefact.support, version: artefact.version } : null,
      );
      if (ouverture === "deja") demander();
      else if (ouverture === "ouvrir" && artefact) {
        avecConfirmationEdition(() => {
          montrerSupport({ fiche: artefact, version: artefact.version });
          void rafraichir();
          demander();
        });
      }
    },
    [support, avecConfirmationEdition, montrerSupport, rafraichir],
  );

  const adopterProjet = useCallback(
    async (fiche: FicheProjet, reste: SuiteDepot = {}, depart?: string | null) => {
      // Une édition à perdre retient dans son projet, comme un autre projet ouvert entre-temps :
      // l'accueil (`null`) n'est alors jamais le projet affiché.
      const adopte = await adopter(fiche, lireEditionModifiee() ? null : depart);
      setSuite({ projet: fiche.id, ...reste });
      setProjetCree(adopte ? null : fiche.nom);
      if (!adopte) return;
      ouvrirConversation(null, { siLibre: true });
      allerAuNiveau(2, { focus: false });
    },
    [adopter, lireEditionModifiee, ouvrirConversation, allerAuNiveau],
  );

  /** `focus` : changement demandé depuis la barre (le focus suit, spec 69). */
  const changerProjet = useCallback(
    (id: string, { focus = false }: { focus?: boolean } = {}) => {
      setSuite((s) => (s?.projet === id ? s : null));
      setProjetCree(null);
      setPublieAilleurs(null);
      ouvrirConversation(null, focus ? null : {});
      choisir(id);
      allerAuNiveau(2, { focus });
    },
    [choisir, ouvrirConversation, allerAuNiveau],
  );

  const creerProjet = useCallback(
    async (nom: string) => {
      const ouvre = await creer(nom);
      setProjetCree(ouvre ? null : nom.trim());
      if (!ouvre) return;
      ouvrirConversation(null, null);
      allerAuNiveau(2, { focus: true });
    },
    [creer, ouvrirConversation, allerAuNiveau],
  );

  // Spec 69 : une ligne de projet cliquée. Le projet ouvert : on y entre, rien d'autre ne change.
  // Un autre : on en change, après confirmation s'il y a une édition de support à perdre.
  const entrerDansProjet = useCallback(
    (id: string) => {
      if (id === projetId) allerAuNiveau(2, { focus: true });
      else avecConfirmationEdition(() => changerProjet(id, { focus: true }));
    },
    [projetId, allerAuNiveau, avecConfirmationEdition, changerProjet],
  );

  const lireFil = useDernier(conversation.fil);
  const supprimerConversation = useCallback(
    async (fil: string) => {
      // Un échec s'affiche dans la liste (message en ligne) et le fil reste ouvert.
      if (!(await conversations.supprimer(fil))) return;
      filsChanges();
      if (fil === lireFil()) ouvrirConversation(null, null);
    },
    [conversations, lireFil, ouvrirConversation, filsChanges],
  );

  // Spec 46 : le serveur déplace le projet dans la corbeille ; ses fils ne sont pas supprimés, ils
  // deviennent orphelins (aucun projet ouvert ne les liste). Le projet ouvert au retour du serveur
  // est relu : l'utilisateur a pu en changer pendant l'attente.
  const lireProjetId = useDernier(projetId);
  const supprimerLeProjet = useCallback(
    async (fiche: FicheProjet) => {
      const fait = await supprimerProjetListe(fiche);
      if (!fait) return false;
      if (fiche.id === lireProjetId()) ouvrirConversation(null, null);
      return true;
    },
    [supprimerProjetListe, lireProjetId, ouvrirConversation],
  );

  const conversationCreee = useCallback(
    (fil: string) => {
      setConversation((c) => ({ ...c, fil }));
      rafraichirConversations();
      filsChanges();
    },
    [rafraichirConversations, filsChanges],
  );

  // Un support vient d'être composé : on l'affiche et on relit le projet pour sa liste. Pendant
  // l'édition d'un autre, il s'annonce seulement.
  const surArtefact = useCallback(
    (artefact: Artefact) => {
      const enEdition = lireEditionOuverte();
      montrerSupport((s) =>
        s && enEdition
          ? { ...s, nouveau: artefact }
          : { fiche: artefact, version: artefact.version },
      );
      void rafraichir();
    },
    [rafraichir, lireEditionOuverte, montrerSupport],
  );

  // Spec 112 : un tableau de bord vient d'être composé ou modifié. Pendant l'édition d'un support, il
  // ne la ferme pas : son étape porte « Ouvrir ».
  const surTableau = useCallback(
    (suivant: TableauDuFil, enTour: boolean) => {
      const demande: TableauOuvert = { ...suivant, par: enTour ? "tour" : "fil" };
      if (!lireEditionOuverte()) montrerTableau(demande);
      // Relu, le projet connaît celui qui vient d'être écrit : il se lit alors comme les autres.
      void rafraichir().then(
        () => setTableau((t) => (t === demande ? { ...suivant, par: "fil" } : t)),
        () => undefined,
      );
    },
    [rafraichir, lireEditionOuverte, montrerTableau],
  );

  // Spec 46 : un support composé dans ce fil retitre le fil, sauf si l'utilisateur l'a renommé.
  const surSupportCompose = useCallback(
    (artefact: Artefact) => {
      if (conversation.fil) void conversations.retitrer(conversation.fil, artefact.titre);
    },
    [conversation.fil, conversations],
  );

  // Une version vient d'être publiée sans le modèle (édition des textes, restauration) : on l'affiche.
  const surVersionPubliee = useCallback(
    (fiche: FicheSupport) => {
      montrerSupport((s) => ({ fiche, version: fiche.version, nouveau: s?.nouveau }));
      void rafraichir();
    },
    [rafraichir, montrerSupport],
  );
  // Spec 107 : une publication finie après un changement de projet s'annonce, sans s'ouvrir dans
  // l'autre. Refaits à chaque projet : le rappel qu'un geste a reçu garde le sien (`projetId`)
  // jusqu'à la fin de l'attente.
  const surPublication = useCallback(
    (fiche: FicheSupport) => {
      if (projetId === lireProjetId()) surVersionPubliee(fiche);
      else setPublieAilleurs({ projet: projetId, fiche });
    },
    [projetId, lireProjetId, surVersionPubliee],
  );
  // Un rejeu finit bien après son geste : pendant une édition, il s'annonce comme un support composé.
  const surRejeu = useCallback(
    (fiche: FicheSupport) => {
      if (projetId === lireProjetId() && lireEditionOuverte()) surArtefact(fiche);
      else surPublication(fiche);
    },
    [projetId, lireProjetId, lireEditionOuverte, surArtefact, surPublication],
  );

  // Une note vient d'être retenue : on relit le projet pour sa mémoire.
  const surMemoire = useCallback(() => void rafraichir(), [rafraichir]);

  const versions = support
    ? Math.max(
        support.fiche.version,
        ouvert?.supports.find((s) => s.support === support.fiche.support)?.versions ?? 0,
      )
    : 0;

  // Le panneau de droite. Le projet est retenu avec ce qu'il montre : changer de projet pendant la
  // sortie ne fait pas lire l'ancienne fiche dans le nouveau. Objet mémorisé : `useSortie` veut une
  // valeur stable.
  const panneauOuvert = useMemo<PanneauOuvert | null>(() => {
    if (!projetId) return null;
    if (support) return { nature: "support", projet: projetId, ...support };
    return tableau ? { nature: "tableau", projet: projetId, ...tableau } : null;
  }, [support, tableau, projetId]);
  // Spec 67 : le volet superposé glisse depuis son bord (300 ms, retour en 200 ms), sauf au clavier.
  // Le mode se lit comme si le panneau était ouvert : fermé, la mise en page passe à « ferme » et la
  // sortie n'aurait plus de place. Superposé, le volet ne prend aucune largeur à la conversation : le
  // garder 200 ms de plus ne décale rien.
  const seraitSuperpose =
    calculerMiseEnPage({
      largeurFenetre,
      supportOuvert: true,
      largeurSupportGardee: largeurSupport,
      choixBarre,
    }).panneau.mode === "superpose";
  const panneauSuperpose = seraitSuperpose ? panneauOuvert : null;
  const [panneauVu, setPanneauVu] = useState(panneauSuperpose !== null);
  const [panneauAnime, setPanneauAnime] = useState(false);
  if (panneauVu !== (panneauSuperpose !== null)) {
    setPanneauVu(panneauSuperpose !== null);
    setPanneauAnime(!dernierGesteAuClavier());
  }
  const sortiePanneau = useSortie(panneauSuperpose, 200);
  const panneauEnSortie =
    seraitSuperpose && panneauAnime && sortiePanneau.sortie && projetId !== null;

  const miseEnPage = calculerMiseEnPage({
    largeurFenetre,
    supportOuvert: panneauOuvert !== null || panneauEnSortie,
    largeurSupportGardee: largeurSupport,
    choixBarre,
    agrandi: agrandi && panneauOuvert?.nature === "tableau",
  });
  const { barre, panneau } = miseEnPage;
  /** Un tableau de bord couvre la fenêtre : ce qu'il cache ne prend ni clic ni focus. */
  const plein = panneau.mode === "plein";

  // « Demander la correction », une trame choisie : le message va dans la saisie, sans partir.
  // Superposé, le panneau la couvre : il se ferme, ses filtres restent pour la prochaine ouverture.
  const lireSeraitSuperpose = useDernier(seraitSuperpose);
  const preparerMessage = useCallback(
    (message: string, remplace?: RegExp) => {
      const preparer = () => lireActionsChat()?.preparerMessage(message, remplace);
      setAgrandi(false);
      if (!lireSeraitSuperpose()) preparer();
      else {
        avecConfirmationEdition(() => {
          setSupport(null);
          cacherTableau();
          preparer();
        });
      }
    },
    [lireSeraitSuperpose, avecConfirmationEdition, cacherTableau],
  );
  // Un dépôt, un contrat ou une métrique modifiés font relire le tableau ouvert.
  const donneesTableau = useMemo(
    () => (tableau ? signatureDonnees(ouvert) : null),
    [tableau, ouvert],
  );
  const barreRepliee = !barre.ouverte;
  const bornerPanneau = (largeur: number) =>
    panneau.separateur
      ? Math.min(Math.max(largeur, panneau.separateur.valuemin), panneau.separateur.valuemax)
      : Math.max(largeur, LARGEUR_PANNEAU_MIN);
  const basculerBarre = () =>
    setChoixBarre(basculerBarreManuellement(barre.ouverte, largeurFenetre));
  const deplierBarre = () => setChoixBarre({ palier: miseEnPage.palier, ouverte: true });
  const replierBarre = () => setChoixBarre({ palier: miseEnPage.palier, ouverte: false });
  // Spec 106 : en superposition, la barre cache ce qu'un choix vient d'ouvrir. Elle se replie, et le
  // focus va à la saisie plutôt qu'au bouton d'ouverture. À appeler dans le geste qui choisit.
  const repliParChoix = useRef(false);
  function replierApresChoix() {
    if (barre.mode !== "superposee") return;
    repliParChoix.current = true;
    replierBarre();
  }
  // La liste des projets se relit à chaque retour : un support a pu être composé entre-temps.
  const versLesProjets = (focus: boolean) => {
    allerAuNiveau(1, { focus });
    void relireListe().catch(() => {});
  };
  // L'avis d'un dépôt, sinon l'annonce d'un projet créé sans être ouvert.
  const bandeau = avis
    ? { texte: avis, fermer: () => setSuite((s) => (s ? { ...s, avis: undefined } : s)) }
    : projetCree
      ? {
          texte: `Projet « ${projetCree} » créé : il est dans la liste des projets.`,
          fermer: () => setProjetCree(null),
        }
      : publieAilleurs
        ? {
            texte: `« ${publieAilleurs.fiche.titre} », version ${publieAilleurs.fiche.version}, est publié dans le projet « ${tousLesProjets.find((p) => p.id === publieAilleurs.projet)?.nom ?? publieAilleurs.projet} ».`,
            fermer: () => setPublieAilleurs(null),
          }
        : null;

  // Barre en superposition : le focus entre dans la barre à l'ouverture et revient au bouton
  // d'ouverture à la fermeture.
  const superpositionOuverte = barre.mode === "superposee" && !barreRepliee;
  const panneauBarre = useRef<HTMLDivElement>(null);
  const boutonBarre = useRef<HTMLButtonElement>(null);
  const superpositionVue = useRef(false);
  useEffect(() => {
    if (superpositionOuverte) {
      // Le niveau caché de la barre (spec 69) est `inert` : on prend le premier contrôle visible.
      const controles =
        panneauBarre.current?.querySelectorAll<HTMLElement>(
          "button:not([disabled]), input:not([disabled]), a[href]",
        ) ?? [];
      [...controles].find((c) => c.closest("[inert],[hidden]") === null)?.focus();
    } else if (superpositionVue.current) {
      const saisie = document.querySelector<HTMLElement>('textarea[aria-label="Message"]');
      (repliParChoix.current && saisie ? saisie : boutonBarre.current)?.focus();
    }
    repliParChoix.current = false;
    superpositionVue.current = superpositionOuverte;
  }, [superpositionOuverte]);

  // Spec 67 : barre et volet superposés glissent depuis leur bord (300 ms, retour en 200 ms), sauf
  // quand l'ouverture ou la fermeture vient du clavier. La sortie garde le panneau monté, `inert`.
  const [barreVue, setBarreVue] = useState(superpositionOuverte);
  const [barreAnimee, setBarreAnimee] = useState(false);
  if (barreVue !== superpositionOuverte) {
    setBarreVue(superpositionOuverte);
    setBarreAnimee(!dernierGesteAuClavier());
  }
  const sortieBarre = useSortie(superpositionOuverte ? "ouverte" : null, 200);
  const barreEnSortie = barre.mode === "superposee" && barreAnimee && sortieBarre.sortie;

  const panneauAffiche = panneauOuvert ?? (panneauEnSortie ? sortiePanneau.rendu : null);
  const ficheTableau =
    panneauAffiche?.nature === "tableau"
      ? ouvert?.tableaux_de_bord?.find((t) => t.tableau === panneauAffiche.tableau)
      : undefined;

  return (
    <div className="relative flex h-dvh overflow-hidden bg-canvas text-body">
      {barre.mode === "icones" ? (
        <div inert={plein} className="contents">
          <BandeIcones
            onDeplier={deplierBarre}
            onOuvrirParametres={() => ouvrirParametres()}
            roueRef={roueRef}
          />
        </div>
      ) : null}
      {barre.mode === "superposee" && barreRepliee && !plein ? (
        <Infobulle libelle="Ouvrir la barre du projet" raccourci="Mod+\" cote="right">
          <button
            ref={boutonBarre}
            type="button"
            aria-label="Ouvrir la barre du projet"
            onClick={deplierBarre}
            className={classes(
              "fixed top-2 left-2 z-20 grid size-8 place-items-center rounded-sm border border-hairline bg-canvas text-ink",
              focusRing,
            )}
          >
            <PanelLeftOpen aria-hidden className="size-4" />
          </button>
        </Infobulle>
      ) : null}
      {barreRepliee && !barreEnSortie ? null : (
        <>
          {barre.mode === "superposee" ? (
            <div
              aria-hidden
              onClick={replierBarre}
              // Au-dessus du volet du support, lui aussi superposé : sinon un clic dessus ne ferme rien.
              className={classes(
                "fixed inset-0 z-40 bg-ink/20 motion-reduce:animate-none",
                barreEnSortie
                  ? "pointer-events-none animate-out duration-200 ease-drawer fill-mode-forwards fade-out-0"
                  : barreAnimee && "animate-in duration-300 ease-drawer fade-in-0",
              )}
            />
          ) : null}
          <div
            ref={panneauBarre}
            inert={barreEnSortie || (plein && barre.mode !== "superposee")}
            {...(barre.mode === "superposee"
              ? { role: "dialog", "aria-label": "Barre du projet", "data-barre-superposee": "" }
              : {})}
            className={
              barre.mode === "superposee"
                ? classes(
                    "fixed inset-y-0 left-0 z-40 w-72 bg-canvas shadow-level-5 motion-reduce:animate-none",
                    barreEnSortie
                      ? "pointer-events-none animate-out duration-200 ease-drawer fill-mode-forwards slide-out-to-left"
                      : barreAnimee && "animate-in duration-300 ease-drawer slide-in-from-left",
                  )
                : "w-72 shrink-0"
            }
            onKeyDown={(event) => {
              if (barre.mode !== "superposee") return;
              const cible = event.target instanceof Node ? event.target : null;
              if (
                echapReplieBarre({
                  key: event.key,
                  defaultPrevented: event.defaultPrevented,
                  dansLaBarre: cible !== null && event.currentTarget.contains(cible),
                  dePortail: evenementDePortail(event.target),
                })
              ) {
                replierBarre();
              }
            }}
          >
            <Barre
              projets={tousLesProjets}
              projetId={projetId}
              ouvert={ouvert}
              erreur={erreur ?? sourcesLiees.erreur}
              supportOuvert={support?.fiche.support ?? null}
              niveau={niveauBarre}
              onSortir={() => versLesProjets(true)}
              onEntrer={entrerDansProjet}
              onCreer={creerProjet}
              onNouvelleConversation={() => {
                replierApresChoix();
                ouvrirFilConfirme(null);
              }}
              onRafraichir={rafraichir}
              onOuvrirSupport={(fiche) => {
                replierApresChoix();
                ouvrirSupport(fiche);
              }}
              avantSortieEdition={avecConfirmationEdition}
              onSupportRetire={retirerSupport}
              onSupportPublie={surRejeu}
              tableaux={{
                ouvert: tableau?.tableau ?? null,
                onOuvrir: (fiche) => {
                  replierApresChoix();
                  ouvrirTableau(fiche);
                },
                onRetire: retirerTableau,
                onNouveau: () => setCatalogue({ ouvert: true, auClavier: dernierGesteAuClavier() }),
              }}
              onOuvrirParametres={ouvrirParametres}
              sourcesVerifiees={sourcesLiees.verifiees}
              roueRef={roueRef}
              feuillesInitiales={suiteOuverte?.feuilles}
              gestionProjets={{
                onRenommer: renommerProjet,
                onDefinirEtat: definirEtatProjet,
                onSupprimer: supprimerLeProjet,
              }}
              nbConversations={nbConversations}
              conversations={{
                conversations: conversations.conversations,
                courante: conversation.fil,
                erreur: conversations.erreur,
                aPlus: conversations.aPlus,
                total: projetId ? nbConversations[projetId] : undefined,
                tours: conversations.tours,
                bandeau: conversations.bandeau,
                recherche: conversations.recherche,
                onOuvrir: (fil) => {
                  replierApresChoix();
                  ouvrirFilConfirme(fil);
                },
                onSupprimer: (fil) => void supprimerConversation(fil),
                onRenommer: conversations.renommer,
                onEpingler: (fil, epingle) => void conversations.epingler(fil, epingle),
                onClasser: (fil, etat) => conversations.classer(fil, etat),
                onArchiver: (c) => void archiverConversation(c),
                onDesarchiver: (fil) => void conversations.desarchiver(fil).then(filsChanges),
                onAnnulerArchivage: () => void conversations.annulerArchivage().then(filsChanges),
                onVoirPlus: () => void conversations.voirPlus(),
                onChercher: (requete) => void conversations.lancerRecherche(requete),
                onFermerRecherche: conversations.fermerRecherche,
              }}
            />
          </div>
        </>
      )}

      <main inert={plein} className="flex min-w-0 flex-1 flex-col">
        {bandeau ? (
          <div
            role="status"
            className={classes(
              "flex shrink-0 items-center justify-between gap-4 border-b border-hairline px-4 py-2 text-body-sm text-ink",
              avis ? "bg-warning-soft" : "bg-canvas-soft",
            )}
          >
            <span className="min-w-0 break-words">{bandeau.texte}</span>
            <button
              type="button"
              onClick={bandeau.fermer}
              className={classes("rounded-sm px-2 text-body-sm-strong", focusRing)}
            >
              Fermer
            </button>
          </div>
        ) : null}
        <div className="min-h-0 flex-1">
          {projetId ? (
            <Chat
              key={`${projetId}:${conversation.cle}`}
              projet={projetId}
              nomProjet={ouvert?.nom}
              reserverBouton={barre.mode === "superposee" && barreRepliee}
              boutonNouvelle={barreRepliee || niveauBarre.niveau === 1}
              projetArchive={tousLesProjets.find((p) => p.id === projetId)?.archive === true}
              onDesarchiverProjet={() => void definirEtatProjet(projetId, { archive: false })}
              threadId={conversation.fil}
              focusDemande={conversation.focus}
              onCree={conversationCreee}
              onArtefact={surArtefact}
              onOuvrirSupport={ouvrirSupport}
              onSupportCompose={surSupportCompose}
              tableauOuvert={tableauConnu ? (tableau?.tableau ?? null) : null}
              onTableau={surTableau}
              onOuvrirTableau={ouvrirTableau}
              filArchive={filArchive}
              aDesSources={ouvert ? ouvert.sources.some((s) => s.archive !== true) : undefined}
              onTour={conversations.signalerTour}
              onMemoire={surMemoire}
              documents={ouvert?.documents?.map((d) => ({ id: d.id, titre: d.titre }))}
              sources={ouvert?.sources.map((s) => s.table)}
              sourcesLiees={Object.keys(ouvert?.liens ?? {})}
              annules={conversation.fil ? ouvert?.annules?.[conversation.fil] : undefined}
              certifiees={ouvert?.certifiees}
              onNouvelleConversation={() => avecConfirmationEdition(() => ouvrirConversation(null))}
              parametresOuverts={parametres}
              onOuvrirParametres={ouvrirParametres}
              onSourceAjoutee={surMemoire}
              onOuvrirFil={ouvrirFilConfirme}
              onRelais={ouvrirRelais}
              avantRelais={avecConfirmationEdition}
              onActionSupport={demanderActionSupport}
              fils={conversations.conversations}
              selecteurSousSaisie={miseEnPage.selecteurSousSaisie}
            />
          ) : (
            <PremierLancement
              projets={projets}
              onChoisir={changerProjet}
              onCreer={creerProjet}
              onAdopter={(fiche, reste) => adopterProjet(fiche, reste, null)}
              onReessayer={() => void reprendreProjets()}
              parametresOuverts={parametres}
              onOuvrirParametres={ouvrirParametres}
            />
          )}
        </div>
      </main>

      {panneauAffiche ? (
        <div
          inert={panneauEnSortie}
          className={
            plein
              ? "absolute inset-y-0 right-0 z-30"
              : panneau.mode === "superpose"
                ? classes(
                    "absolute inset-y-0 right-0 z-30 shadow-level-5 motion-reduce:animate-none",
                    panneauEnSortie
                      ? "pointer-events-none animate-out duration-200 ease-drawer fill-mode-forwards slide-out-to-right"
                      : panneauAnime && "animate-in duration-300 ease-drawer slide-in-from-right",
                  )
                : "relative shrink-0"
          }
          style={{ width: panneau.largeur }}
        >
          {panneau.separateur ? (
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label={
                panneauAffiche.nature === "support"
                  ? "Redimensionner le support"
                  : "Redimensionner le tableau de bord"
              }
              aria-valuenow={panneau.separateur.valuenow}
              aria-valuemin={panneau.separateur.valuemin}
              aria-valuemax={panneau.separateur.valuemax}
              tabIndex={0}
              onPointerDown={(event) => {
                event.currentTarget.setPointerCapture(event.pointerId);
              }}
              onPointerMove={(event) => {
                if (event.buttons === 1)
                  setLargeurSupport(bornerPanneau(window.innerWidth - event.clientX));
              }}
              onKeyDown={(event) => {
                if (event.key === "ArrowLeft")
                  setLargeurSupport(bornerPanneau(panneau.largeur + 32));
                if (event.key === "ArrowRight")
                  setLargeurSupport(bornerPanneau(panneau.largeur - 32));
              }}
              className={classes(
                "absolute inset-y-0 -left-1 z-10 w-2 cursor-col-resize hover:bg-hairline-strong/40 focus-visible:bg-hairline-strong/40",
                "focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-ring",
              )}
            />
          ) : null}
          {panneauAffiche.nature === "support" ? (
            <Support
              ref={commandesSupport}
              largeurPanneau={panneau.largeur}
              projet={panneauAffiche.projet}
              fiche={panneauAffiche.fiche}
              version={panneauAffiche.version}
              versions={versions}
              onVersion={(version) => setSupport((s) => (s ? { ...s, version } : s))}
              onFermer={fermerSupport}
              onPublie={surPublication}
              onRejoue={surRejeu}
              onAutomatise={() => void rafraichir()}
              onOuvrirParametres={ouvrirParametres}
              automatisations={ouvert?.automatisations}
              qualite={ouvert?.qualite}
              contrats={ouvert?.contrats}
              onEditionModifiee={setEditionModifiee}
              onEditionOuverte={setEditionOuverte}
              nouveau={panneauAffiche.nouveau}
              onOuvrirNouveau={ouvrirSupport}
              actionDemandee={actionSupport}
              onActionTraitee={actionSupportTraitee}
            />
          ) : (
            <TableauDeBord
              key={`${panneauAffiche.projet}/${panneauAffiche.tableau}`}
              projet={panneauAffiche.projet}
              tableau={panneauAffiche.tableau}
              // La fiche du projet relu suit un renommage, et une version venue d'ailleurs.
              titre={ficheTableau?.titre ?? panneauAffiche.titre}
              version={Math.max(panneauAffiche.version, ficheTableau?.version ?? 0)}
              donnees={donneesTableau}
              agrandi={plein}
              onAgrandir={plein || panneau.largeur < largeurFenetre ? setAgrandi : undefined}
              onFermer={fermerTableau}
              onCorriger={preparerMessage}
              onChange={rafraichir}
            />
          )}
        </div>
      ) : null}

      <AlertDialog
        open={sortieEnAttente !== null}
        onOpenChange={(ouvert) => {
          if (!ouvert) setSortieEnAttente(null);
        }}
      >
        <AlertDialogContent {...retourFocus}>
          <AlertDialogHeader>
            <AlertDialogTitle>Quitter la modification des textes ?</AlertDialogTitle>
            <AlertDialogDescription>
              Tu as des saisies non publiées. Si tu continues, tes changements seront perdus.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Continuer la modification</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const action = sortieEnAttente;
                setSortieEnAttente(null);
                commandesSupport.current?.quitterEdition();
                action?.();
              }}
            >
              Quitter sans publier
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <Parametres
        open={parametres}
        onOpenChange={basculerParametres}
        rubrique={rubriqueDemandee}
        cible={cibleParametres}
        projet={ouvert}
        onChange={rafraichir}
        onOuvrirSupport={surRejeu}
        retourFocus={roueRef}
        parRaccourci={parametresParRaccourci}
      />

      {catalogue && projetId ? (
        <GardeChargement
          echec={<CatalogueIndisponible open={catalogue.ouvert} onFermer={fermerCatalogue} />}
        >
          <Suspense fallback={null}>
            <CatalogueTrames
              projet={projetId}
              open={catalogue.ouvert}
              sansAnimation={catalogue.auClavier}
              onFermer={fermerCatalogue}
              onChoisir={(nom) => {
                replierApresChoix();
                preparerMessage(messageTrame(nom), MESSAGE_TRAME);
              }}
            />
          </Suspense>
        </GardeChargement>
      ) : null}

      <PilotagePalette
        projets={projets}
        projetId={projetId}
        ouvert={ouvert}
        conversations={conversations.conversations}
        conversationCourante={conversation.fil}
        support={support ? { fiche: support.fiche, version: support.version, versions } : null}
        onChoisirProjet={(id) => avecConfirmationEdition(() => changerProjet(id))}
        onAdopter={(fiche, depart) => void adopterProjet(fiche, {}, depart)}
        onAllerAuxProjets={() => {
          deplierBarre();
          versLesProjets(false);
        }}
        onOuvrirConversation={ouvrirFilConfirme}
        onActionSupport={(action) => demanderActionSupport(action, null)}
        onNouvelleConversation={() => avecConfirmationEdition(() => ouvrirConversation(null))}
        onOuvrirSupport={ouvrirSupport}
        tableau={tableau?.tableau ?? null}
        onOuvrirTableau={ouvrirTableau}
        onChangerVersionSupport={(version) =>
          avecConfirmationEdition(() => setSupport((s) => (s ? { ...s, version } : s)))
        }
        onFermerSupport={fermerSupport}
        onOuvrirParametres={ouvrirParametresAuClavier}
        onBasculerBarre={basculerBarre}
        onDeplierBarre={deplierBarre}
      />

      <DepotFenetre
        projet={projetId}
        onProjetCree={(fiche, reste) => void adopterProjet(fiche, reste, null)}
        onDepose={surMemoire}
        onJoindre={joindreAuMessage}
      />
    </div>
  );
}
