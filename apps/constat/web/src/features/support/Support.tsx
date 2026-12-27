import {
  useCallback,
  useEffect,
  useEffectEvent,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type Ref,
  type RefObject,
} from "react";
import { DropdownMenu } from "radix-ui";
import {
  Check,
  ChevronDown,
  Columns2,
  Download,
  FileCode2,
  FileText,
  History,
  Info,
  Pencil,
  Play,
  Printer,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
  X,
} from "lucide-react";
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
import { Button } from "@/components/ui/button";
import { DropdownMenuContent } from "@/components/ui/dropdown-menu";
import { useRetourFocus } from "@/components/useRetourFocus";
import { LIENS_DIRECTS, type OuvrirParametres } from "@/features/parametres/rubriques";
import {
  Diaporama,
  type CommandesDiaporama,
  type Deplacement,
} from "@/features/visionneuse/Diaporama";
import type { EditionTextes } from "@/features/visionneuse/composants/rendu";
import { CompteRendu, type ChoixPages } from "@/features/visionneuse/CompteRendu";
import { exporterDiaporamaHtml, imprimerPdf } from "@/features/visionneuse/export";
import { cheminCorrespondant, indexDuChemin } from "@/features/visionneuse/navigation";
import { diapositiveDuTexte } from "@/features/visionneuse/textes";
import type { LectureSupport } from "@/features/visionneuse/types";
import {
  apercuEdition,
  estPreuvesNonDisponibles,
  estRefusAncienMoteur,
  exporterMethode,
  lirePreuves,
  lireSupport,
  lireTextes,
  publierEdition,
  rejouer,
  restaurerVersion,
  type ApercuEdition,
  type Automatisation,
  type Changement,
  type ContratOuvert,
  type ControleQualite,
  type FicheSupport,
  type PreuvesDisponibles,
  type TexteSupport,
} from "@/lib/projets";
import { DIAPORAMA } from "@/lib/repliFocus";
import { telechargerBlob } from "@/lib/telechargement";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import { Automatiser } from "./Automatiser";
import { AvisSupport } from "./AvisSupport";
import { ComparaisonSupport } from "./ComparaisonSupport";
import { CompteRenduRejeu, type ArretRejeu } from "./CompteRenduRejeu";
import { decisionAction, type ActionDemandee } from "./actionDemandee";
import {
  ajouterChangement,
  apercuSousContrats,
  changementMiseEnAvant,
  cheminApresDeplacement,
  retourArriere,
  versApres,
} from "./editionEnCours";
import { EditionMiseEnScene, MenusComposition } from "./EditionMiseEnScene";
import { ReservesSupport } from "./ReservesSupport";
import { repartirEnTeteSupport, type ActionEnTete } from "./enTete";
import {
  CLASSE_ITEM_MENU,
  CLASSE_MENU,
  MenuActionsEnTete,
  type ItemMenuEnTete,
} from "./MenuActionsEnTete";
import { libelleConfiance, type ConfianceSupport, type FicheConfiance } from "./preuves";
import { etatTextes, injoignable, type LectureTextes } from "./etatTextes";
import { bandeauRejeuSupport } from "./rejeuPropose";
import { cibleEditionRemarque, type RemarqueRelecture } from "./relecture";
import {
  alertesVersion,
  avertissementsConnus,
  entreeMenuVersion,
  libelleVersion,
  reservesAChercher,
  type FicheVersion,
} from "./versions";
import { VoletPreuves, type EtatLecturePreuves } from "./VoletPreuves";

/** Ce que le parent commande à l'édition en cours quand une sortie passe par lui. */
export interface CommandesSupport {
  /** Sortie demandée : un « Publier » retenu ne part plus pendant la question. */
  oublierPublication: () => void;
  /** Sortie confirmée : les changements sont abandonnés, l'édition ne revient pas. */
  quitterEdition: () => void;
}

interface Props {
  ref?: Ref<CommandesSupport>;
  projet: string;
  /** Dernière fiche connue du support. */
  fiche: FicheSupport;
  /** Version affichée. */
  version: number;
  /** Nombre de versions connues. */
  versions: number;
  onVersion: (version: number) => void;
  /** Le parent confirme d'abord s'il y a des saisies non publiées (`onEditionModifiee`). */
  onFermer: () => void;
  /** Une version vient d'être publiée sans le modèle (édition, restauration) : l'afficher. */
  onPublie: (fiche: FicheSupport) => void;
  /** Un rejeu ou une restauration a publié : l'afficher, ou l'annoncer si une édition est ouverte.
   * Sinon `onPublie`. */
  onRejoue?: (fiche: FicheSupport) => void;
  /** Une automatisation vient d'être créée ou rejouée : relire le projet. */
  onAutomatise: () => void;
  /** Lien direct : ouvre les Paramètres sur une rubrique (spec 13). */
  onOuvrirParametres?: OuvrirParametres;
  /** Automatisations du projet, pour le bandeau « Données plus récentes » (spec 47). */
  automatisations?: Automatisation[];
  /** Contrôles de qualité par table, pour vérifier les tests bloquants au rejeu (spec 47). */
  qualite?: Record<string, ControleQualite>;
  /** Contrats par table, pour la sévérité des tests de qualité (spec 47). */
  contrats?: Record<string, ContratOuvert>;
  /** Fiches connues de chaque version du support, si fournies par le parent (spec 47). */
  fichesVersions?: FicheVersion[];
  /** Des saisies non publiées existent en mode modification : le parent confirme avant de fermer. */
  onEditionModifiee?: (modifiee: boolean) => void;
  /** Le mode modification est ouvert, avec ou sans saisie. */
  onEditionOuverte?: (ouverte: boolean) => void;
  /** Support arrivé pendant une édition : annoncé ici, il ne la remplace pas. */
  nouveau?: FicheSupport | null;
  onOuvrirNouveau?: (fiche: FicheSupport) => void;
  /** Largeur du panneau (spec 49) : sous 560 px, les actions passent dans un menu « … ». */
  largeurPanneau?: number;
  /** Action demandée par une suite ou la palette : exécutée ici, quel que soit l'affichage. */
  actionDemandee?: ActionDemandee | null;
  /** L'action demandée est exécutée (ou sans objet) : le parent peut l'oublier. */
  onActionTraitee?: () => void;
}

type Lecture =
  | { etat: "chargement" }
  | ({ etat: "pret" } & LectureSupport)
  /** `ancienMoteur` : version publiée avant la spec 55, que seule la restauration rouvre. */
  | { etat: "erreur"; message: string; ancienMoteur: boolean };

type OngletSupport = "diaporama" | "compte_rendu" | "preuves";
const LIBELLES_ONGLETS: Record<OngletSupport, string> = {
  diaporama: "Diaporama",
  compte_rendu: "Compte rendu",
  preuves: "Preuves",
};

function styleBadgeConfiance(confiance: ConfianceSupport | undefined): string {
  if (confiance === "verifie" || confiance === "verifie_avec_citations") {
    return "bg-link-bg-soft text-link-deep";
  }
  if (confiance === "a_verifier") return "bg-warning-soft text-warning-deep";
  if (confiance === "non_verifie") return "bg-error-soft text-error-deep";
  return "bg-canvas-soft-2 text-body";
}

function IconeConfiance({ confiance }: { confiance: ConfianceSupport | undefined }) {
  if (confiance === "verifie" || confiance === "verifie_avec_citations") {
    return <ShieldCheck aria-hidden className="size-3.5 shrink-0" />;
  }
  if (confiance === "a_verifier") {
    return <TriangleAlert aria-hidden className="size-3.5 shrink-0" />;
  }
  if (confiance === "non_verifie") return <ShieldAlert aria-hidden className="size-3.5 shrink-0" />;
  return <Info aria-hidden className="size-3.5 shrink-0" />;
}

function ficheDepuisPreuves(
  base: FicheSupport,
  numero: number,
  preuves: PreuvesDisponibles,
): FicheVersion {
  return {
    support: base.support,
    version: numero,
    titre: base.titre,
    diapositives: base.diapositives,
    avertissements: preuves.avertissements ?? [],
    origine: preuves.origine,
    publie_le: preuves.publie_le,
    confiance: preuves.confiance,
    textes_non_verifies: preuves.textes_non_verifies,
    provenance: preuves.provenance,
    sens: preuves.sens,
    reserves: preuves.reserves,
    eclairages: preuves.eclairages,
  };
}

function telechargerFichier(contenu: string, nom: string, type: string) {
  telechargerBlob(new Blob([contenu], { type }), nom);
}

/**
 * Spec 89 : l'édition en cours d'une version (`cle`). `apercu` : le support redessiné par
 * Python avec `changements` (null pendant la lecture du premier), avec la signature des contrats
 * sous lesquels il a été demandé : sous d'autres contrats, il n'est pas affiché.
 */
interface EtatEdition {
  cle: string;
  changements: Changement[];
  apercu: { valeur: ApercuEdition; contrats: string } | null;
  occupe: boolean;
  /** « Publier » cliqué : la publication part dès que l'aperçu attendu est accepté. */
  aPublier: boolean;
  erreur: string | null;
  /** Texte refusé par le serveur : son champ se rouvre sur la saisie jusqu'à l'acceptation. */
  saisieRefusee: { chemin: string; saisie: string } | null;
}

export function Support({
  ref,
  projet,
  fiche,
  version,
  versions,
  onVersion,
  onFermer,
  onPublie,
  onRejoue = onPublie,
  onAutomatise,
  onOuvrirParametres,
  automatisations,
  qualite,
  contrats,
  fichesVersions,
  onEditionModifiee,
  onEditionOuverte,
  nouveau,
  onOuvrirNouveau,
  largeurPanneau = 720,
  actionDemandee,
  onActionTraitee,
}: Props) {
  // La lecture porte sa clé : un résultat d'un autre support ou d'une autre version est ignoré.
  const cle = `${projet}/${fiche.support}/${version}`;
  const cleSupport = `${projet}/${fiche.support}`;
  const [lecture, setLecture] = useState<{
    cle: string;
    cleSupport: string;
    contrats: string;
    valeur: Lecture;
  } | null>(null);
  // Textes de la version (null : version sans `rejeu.json`, ni modifiable ni automatisable).
  const [textesLus, setTextesLus] = useState<LectureTextes<TexteSupport> | null>(null);
  // Édition en cours (spec 89), liée à sa version : changer de version quitte le mode.
  const [edition, setEdition] = useState<EtatEdition | null>(null);
  // Un texte est retouché dans son champ, pas encore validé.
  const [texteEnCours, setTexteEnCours] = useState(false);
  const [actionEnAttente, setActionEnAttente] = useState<(() => void) | null>(null);
  const retourFocus = useRetourFocus(DIAPORAMA);
  const [automatiser, setAutomatiser] = useState(false);
  // Spec 93 : l'onglet suit la mise en page du support jusqu'à un choix de l'utilisateur, qui vaut
  // pour ce support tant qu'il garde cette mise en page.
  const forme: OngletSupport =
    fiche.mise_en_page?.forme === "compte_rendu" ? "compte_rendu" : "diaporama";
  const cleOnglet = `${cleSupport}/${forme}`;
  const [ongletChoisi, setOngletChoisi] = useState<{ cle: string; onglet: OngletSupport } | null>(
    null,
  );
  const [pagesChoisies, setPagesChoisies] = useState<{ cle: string; choix: ChoixPages } | null>(
    null,
  );
  const compteRenduLu =
    lecture?.cle === cle && lecture.valeur.etat === "pret" && lecture.valeur.support.compte_rendu
      ? { ...lecture.valeur.support, compte_rendu: lecture.valeur.support.compte_rendu }
      : null;
  const voulu = ongletChoisi?.cle === cleOnglet ? ongletChoisi.onglet : forme;
  // Un serveur d'avant la spec 93 ne rend pas de pages : le diaporama reste.
  const sansPages = lecture?.cle === cle && lecture.valeur.etat === "pret" && !compteRenduLu;
  const onglet: OngletSupport = voulu === "compte_rendu" && sansPages ? "diaporama" : voulu;
  const choixPages = pagesChoisies?.cle === cle ? pagesChoisies.choix : "demandee";
  const setOnglet = (suivant: OngletSupport) =>
    setOngletChoisi({ cle: cleOnglet, onglet: suivant });
  const [preuvesDemandees, setPreuvesDemandees] = useState<string | null>(null);
  const [preuvesLues, setPreuvesLues] = useState<{
    cle: string;
    valeur: EtatLecturePreuves;
  } | null>(null);
  // Cache des fiches chargées par version (spec 47 : menu des versions et alertes par version).
  const [cacheVersions, setCacheVersions] = useState<{
    cleSupport: string;
    parVersion: Record<number, FicheVersion>;
  }>({ cleSupport, parVersion: {} });
  // Comparaison de deux versions (`{ cleSupport, versionA, versionB }` ; null hors comparaison).
  const [comparaison, setComparaison] = useState<{
    cleSupport: string;
    versionA: number;
    versionB: number;
  } | null>(null);
  const [confirmerRestauration, setConfirmerRestauration] = useState(false);
  // Action choisie dans le menu des versions, lancée une fois le menu fermé : une boîte ouverte
  // pendant la fermeture du menu laisserait `pointer-events: none` sur le body et perdrait le focus.
  const suiteMenu = useRef<(() => void) | null>(null);
  const [occupeAction, setOccupeAction] = useState(false);
  const [erreurAction, setErreurAction] = useState<string | null>(null);
  const [arretRejeu, setArretRejeu] = useState<ArretRejeu | null>(null);

  // Diapositive affichée, par son chemin, pour le support (et non la version) : une nouvelle
  // version, un rejeu ou un changement de version restent sur le même chemin quand il existe ;
  // le diaporama retombe sur le plus proche parent sinon (`cheminCorrespondant`).
  const [vue, setVue] = useState<{ cle: string; chemin: string } | null>(null);
  const diaporama = useRef<CommandesDiaporama>(null);
  // Spec 89 : la liste proposée au serveur (base du changement suivant, même si deux gestes
  // partent dans le même tour, comme la perte du focus d'un texte puis un clic sur une barre), la
  // dernière acceptée (rendue après un refus) et le numéro de la dernière demande d'aperçu (une
  // réponse plus ancienne est ignorée).
  const listeProposee = useRef<Changement[]>([]);
  const listeAcceptee = useRef<Changement[]>([]);
  const demandeApercu = useRef(0);
  const boutonVersionsRef = useRef<HTMLButtonElement>(null);
  const ongletDiaporamaRef = useRef<HTMLButtonElement>(null);
  const ongletCompteRenduRef = useRef<HTMLButtonElement>(null);
  const ongletPreuvesRef = useRef<HTMLButtonElement>(null);
  const blocAvertissements = useRef<HTMLDivElement>(null);
  const textes = textesLus?.cle === cle ? textesLus.valeur : null;
  const etatDesTextes = etatTextes(textesLus, cle);
  const enComparaison = comparaison?.cleSupport === cleSupport ? comparaison : null;
  const enCompteRendu = !enComparaison && onglet === "compte_rendu";
  const editionCourante = edition?.cle === cle ? edition : null;
  const enEdition =
    !enComparaison && onglet === "diaporama" && editionCourante !== null && textes !== null;
  // Un changement de contrat (colonne marquée ou démarquée sensible) change ce que `lire_support`
  // masque : le parent rafraîchit le projet après `definir_contrat`, ce qui relit le support.
  const signatureContrats = useMemo(() => JSON.stringify(contrats ?? null), [contrats]);
  // Un aperçu demandé sous d'autres contrats disparaît dès ce rendu, sans attendre l'effet qui
  // le redemande : il pourrait montrer en clair une colonne devenue sensible.
  const apercu = enEdition
    ? apercuSousContrats(editionCourante?.apercu ?? null, signatureContrats)
    : null;
  const besoinPreuves =
    onglet === "preuves" ||
    preuvesDemandees === cle ||
    version !== fiche.version ||
    reservesAChercher(fiche);

  // Le parent sait s'il y a des saisies à perdre (changement de projet, de conversation, de support).
  // Un geste dont l'aperçu est attendu en est une : le clic qui part d'un texte ouvert le valide. Un
  // texte en cours de frappe aussi : un raccourci clavier part sans que son champ perde le focus.
  const gesteAttendu = apercu !== null && editionCourante?.occupe === true;
  const editionAPerdre =
    enEdition && ((editionCourante?.changements.length ?? 0) > 0 || gesteAttendu || texteEnCours);
  // Avant le geste suivant : un raccourci peut partir dans la foulée de la dernière frappe.
  useLayoutEffect(() => {
    onEditionModifiee?.(editionAPerdre);
    return () => onEditionModifiee?.(false);
  }, [editionAPerdre, onEditionModifiee]);
  useEffect(() => {
    onEditionOuverte?.(enEdition);
    return () => onEditionOuverte?.(false);
  }, [enEdition, onEditionOuverte]);

  useEffect(() => {
    let annule = false;
    lireTextes(projet, fiche.support, version)
      .then((valeur) => {
        if (!annule) setTextesLus({ cle, valeur });
      })
      .catch((echec: unknown) => {
        if (!annule) setTextesLus({ cle, valeur: null, injoignable: injoignable(echec) });
      });
    return () => {
      annule = true;
    };
  }, [cle, projet, fiche.support, version]);

  // Relit le support à chaque changement de contrat (voir `signatureContrats`).
  useEffect(() => {
    let annule = false;
    lireSupport(projet, fiche.support, version)
      .then((lu) => {
        if (!annule)
          setLecture({
            cle,
            cleSupport,
            contrats: signatureContrats,
            valeur: { etat: "pret", ...lu },
          });
      })
      .catch((e: unknown) => {
        if (!annule) {
          setLecture({
            cle,
            cleSupport,
            contrats: signatureContrats,
            valeur: {
              etat: "erreur",
              message: messageErreur(e),
              ancienMoteur: estRefusAncienMoteur(e),
            },
          });
        }
      });
    return () => {
      annule = true;
    };
  }, [cle, cleSupport, projet, fiche.support, version, signatureContrats]);

  useEffect(() => {
    if (!besoinPreuves) return;
    let annule = false;
    lirePreuves(projet, fiche.support, version)
      .then((resultat) => {
        if (annule) return;
        setPreuvesLues({ cle, valeur: { etat: "pret", resultat } });
        if (!estPreuvesNonDisponibles(resultat)) {
          const ficheLue = ficheDepuisPreuves(fiche, version, resultat);
          setCacheVersions((precedent) => ({
            cleSupport,
            parVersion: {
              ...(precedent.cleSupport === cleSupport ? precedent.parVersion : {}),
              [version]: ficheLue,
            },
          }));
        }
      })
      .catch((e: unknown) => {
        if (!annule) {
          setPreuvesLues({ cle, valeur: { etat: "erreur", message: messageErreur(e) } });
        }
      });
    return () => {
      annule = true;
    };
  }, [besoinPreuves, cle, cleSupport, projet, fiche, version]);

  const chargerInfosVersions = useCallback(() => {
    const connu = cacheVersions.cleSupport === cleSupport ? cacheVersions.parVersion : {};
    const externes = new Set((fichesVersions ?? []).map((f) => f.version));
    for (let n = 1; n <= versions; n += 1) {
      if (n === fiche.version || connu[n] || externes.has(n)) continue;
      lirePreuves(projet, fiche.support, n)
        .then((resultat) => {
          const entree: FicheVersion = estPreuvesNonDisponibles(resultat)
            ? {
                support: fiche.support,
                version: n,
                titre: fiche.titre,
                diapositives: fiche.diapositives,
                avertissements: [],
              }
            : ficheDepuisPreuves(fiche, n, resultat);
          setCacheVersions((precedent) => ({
            cleSupport,
            parVersion: {
              ...(precedent.cleSupport === cleSupport ? precedent.parVersion : {}),
              [n]: entree,
            },
          }));
        })
        .catch(() => undefined);
    }
  }, [cacheVersions, cleSupport, fichesVersions, versions, fiche, projet]);

  const fichesHistorique = useMemo<FicheVersion[]>(() => {
    const parNumero = new Map<number, FicheVersion>();
    for (const f of fichesVersions ?? []) {
      parNumero.set(f.version, f);
    }
    if (cacheVersions.cleSupport === cleSupport) {
      for (const [k, f] of Object.entries(cacheVersions.parVersion)) {
        const n = Number(k);
        const existante = parNumero.get(n);
        parNumero.set(n, existante ? { ...f, ...existante } : f);
      }
    }
    const existanteDerniere = parNumero.get(fiche.version);
    parNumero.set(fiche.version, existanteDerniere ? { ...existanteDerniere, ...fiche } : fiche);
    return Array.from({ length: versions }, (_, i) => i + 1).map(
      (n) =>
        parNumero.get(n) ?? {
          support: fiche.support,
          version: n,
          titre: fiche.titre,
          diapositives: fiche.diapositives,
          avertissements: [],
        },
    );
  }, [fichesVersions, cacheVersions, cleSupport, fiche, versions]);

  const ficheParVersion = useMemo(
    () => new Map(fichesHistorique.map((f) => [f.version, f])),
    [fichesHistorique],
  );
  const ficheRegardee = ficheParVersion.get(version) ?? fiche;

  const courante: Lecture = lecture?.cle === cle ? lecture.valeur : { etat: "chargement" };
  const cheminAffiche = vue?.cle === cleSupport ? vue.chemin : null;

  // Spec 89 : en édition, le diaporama dessine l'aperçu de l'édition en cours.
  // Spec 106 : la version d'avant reste à l'écran pendant la lecture de la suivante. Jamais après un
  // changement de contrat : une colonne devenue sensible n'attend pas la relecture pour disparaître.
  const precedente =
    courante.etat === "chargement" &&
    lecture?.cleSupport === cleSupport &&
    lecture.contrats === signatureContrats &&
    lecture.valeur.etat === "pret"
      ? lecture.valeur
      : null;
  const dessinee = courante.etat === "pret" ? courante : precedente;
  const supportAffiche = apercu?.support ?? dessinee?.support ?? null;
  const logoAffiche = apercu ? apercu.logo : (dessinee?.logo ?? null);
  const pagesPrecedentes = precedente?.support.compte_rendu;
  const compteRenduAffiche =
    compteRenduLu ??
    (precedente && pagesPrecedentes
      ? { ...precedente.support, compte_rendu: pagesPrecedentes }
      : null);
  const diapositiveAffichee = useMemo(() => {
    if (!supportAffiche) return null;
    const liste = supportAffiche.diapositives;
    return (
      liste[Math.max(0, indexDuChemin(liste, cheminCorrespondant(liste, cheminAffiche)))] ?? null
    );
  }, [supportAffiche, cheminAffiche]);

  // Demande l'aperçu d'une liste de changements ; acceptée, elle devient l'édition en cours
  // (`apres` suit, pour rester sur une diapositive déplacée) ; refusée, la précédente reste.
  const envoyerApercu = useCallback(
    (
      liste: Changement[],
      cleEdition: string,
      apres?: () => void,
      saisie?: { chemin: string; saisie: string },
    ) => {
      listeProposee.current = liste;
      demandeApercu.current += 1;
      const numero = demandeApercu.current;
      const contratsDemande = signatureContrats;
      setEdition((e) =>
        e?.cle === cleEdition ? { ...e, occupe: true, erreur: null, saisieRefusee: null } : e,
      );
      apercuEdition(projet, fiche.support, version, liste)
        .then((resultat) => {
          if (numero !== demandeApercu.current) return;
          listeAcceptee.current = liste;
          setEdition((e) =>
            e?.cle === cleEdition
              ? {
                  ...e,
                  changements: liste,
                  apercu: { valeur: resultat, contrats: contratsDemande },
                  occupe: false,
                  aPublier: e.aPublier && liste.length > 0,
                  erreur: null,
                  saisieRefusee: null,
                }
              : e,
          );
          apres?.();
        })
        .catch((echec: unknown) => {
          if (numero !== demandeApercu.current) return;
          listeProposee.current = listeAcceptee.current;
          setEdition((e) =>
            e?.cle === cleEdition
              ? {
                  ...e,
                  occupe: false,
                  aPublier: false,
                  erreur: messageErreur(echec),
                  saisieRefusee: saisie ?? null,
                }
              : e,
          );
        });
    },
    [projet, fiche.support, version, signatureContrats],
  );

  // Après un changement de contrat, l'édition ouverte redemande son aperçu (l'ancien est déjà
  // caché par `apercuSousContrats`), avec la liste proposée : un geste en vol n'est pas perdu.
  // La nouvelle demande rend caduque la précédente ; refusée, le support relu reste affiché.
  const contratsVus = useRef(signatureContrats);
  const cleEdition = edition?.cle ?? null;
  useEffect(() => {
    if (contratsVus.current === signatureContrats) return;
    contratsVus.current = signatureContrats;
    if (cleEdition === cle) envoyerApercu(listeProposee.current, cle);
  }, [signatureContrats, cleEdition, cle, envoyerApercu]);

  // Un changement de plus. Un déplacement ou un ajout garde à l'écran la diapositive concernée.
  const changer = useCallback(
    (changement: Changement) => {
      const chemins = Object.keys(apercu?.possibles.diapositives ?? {});
      const suite =
        changement.type === "ordre"
          ? cheminApresDeplacement(chemins, changement.chemin, changement.vers)
          : changement.type === "ajouter" && changement.vers !== undefined
            ? cheminApresDeplacement(chemins, null, changement.vers)
            : null;
      envoyerApercu(
        ajouterChangement(listeProposee.current, changement),
        cle,
        suite === null ? undefined : () => setVue({ cle: cleSupport, chemin: suite }),
        changement.type === "texte"
          ? { chemin: changement.chemin, saisie: changement.texte }
          : undefined,
      );
    },
    [apercu, cle, cleSupport, envoyerApercu],
  );

  // Édition dans la diapositive (spec 89) : texte en place et clic de mise en avant. Rien tant
  // qu'un aperçu est attendu : les chemins de l'aperçu affiché ne sont plus ceux de la liste
  // proposée (un titre après un déplacement, une mise en avant qui vient de changer).
  const occupeEdition = editionCourante?.occupe ?? false;
  const saisieRefusee = editionCourante?.saisieRefusee ?? null;
  const editionAuClic = useMemo<EditionTextes | null>(() => {
    if (!apercu || occupeEdition) return null;
    const { support } = apercu;
    return {
      editables: new Set(apercu.textes.map((t) => t.chemin)),
      saisieRefusee,
      onAbandon: () =>
        setEdition((e) => (e?.cle === cle ? { ...e, erreur: null, saisieRefusee: null } : e)),
      onSaisie: setTexteEnCours,
      onTexte: (chemin: string, texte: string) => changer({ type: "texte", chemin, texte }),
      onMiseEnAvant: (cheminGraphique: string, categorie: string) => {
        const graphique = support.diapositives
          .flatMap((d) => ("graphiques" in d ? d.graphiques : []))
          .find((g) => g.chemin === cheminGraphique);
        changer(
          changementMiseEnAvant(cheminGraphique, categorie, graphique?.mise_en_avant ?? null),
        );
      },
    };
  }, [apercu, occupeEdition, saisieRefusee, cle, changer]);

  // Glisser-déposer des vignettes : seules les diapositives de contenu de la demande bougent.
  const deplacement = useMemo<Deplacement | null>(
    () =>
      apercu && !occupeEdition
        ? {
            deplacables: new Set(Object.keys(apercu.possibles.diapositives)),
            onDeplacer: (chemin, vers) => changer({ type: "ordre", chemin, vers }),
          }
        : null,
    [apercu, occupeEdition, changer],
  );
  const lecturePreuves: EtatLecturePreuves =
    preuvesLues?.cle === cle ? preuvesLues.valeur : { etat: "chargement" };

  // Badge de confiance : lu dans la fiche de la version affichée ou ses preuves.
  const ficheBadge: FicheConfiance =
    lecturePreuves.etat === "pret"
      ? estPreuvesNonDisponibles(lecturePreuves.resultat)
        ? {}
        : lecturePreuves.resultat
      : ficheRegardee;
  const chargementBadge =
    version !== fiche.version &&
    ficheRegardee.confiance === undefined &&
    lecturePreuves.etat === "chargement";
  const texteConfiance = chargementBadge ? "Lecture des preuves" : libelleConfiance(ficheBadge);

  // Spec 47 : les avertissements et textes non vérifiés sont toujours ceux de la version regardée.
  const alertes = alertesVersion(fichesHistorique, version);
  const aDesReserves = alertes.reserves.length > 0 || alertes.sens.length > 0;
  const nonVerifies =
    alertes.nonVerifies ??
    (version !== fiche.version && ficheBadge.confiance === "non_verifie"
      ? libelleConfiance(ficheBadge)
      : null);

  // Spec 47 : bandeau « Données plus récentes disponibles » pour un support issu d'automatisation.
  const bandeauRejeu = useMemo(
    () => bandeauRejeuSupport(fiche, automatisations ?? [], qualite, contrats),
    [fiche, automatisations, qualite, contrats],
  );

  function avecConfirmationSortie(action: () => void) {
    if (editionAPerdre) {
      oublierPublication();
      setActionEnAttente(() => action);
      return;
    }
    action();
  }

  function oublierPublication() {
    setEdition((e) => (e?.aPublier ? { ...e, aPublier: false } : e));
  }

  function quitterEdition() {
    // Une réponse d'aperçu encore attendue ne rouvre rien.
    demandeApercu.current += 1;
    listeProposee.current = [];
    listeAcceptee.current = [];
    setEdition(null);
  }

  useImperativeHandle(ref, () => ({ oublierPublication, quitterEdition }));

  // Spec 89 : le mode édition s'ouvre sur la version affichée, par l'aperçu sans changement.
  function commencerEdition() {
    setComparaison(null);
    setOnglet("diaporama");
    listeAcceptee.current = [];
    setEdition({
      cle,
      changements: [],
      apercu: null,
      occupe: true,
      aPublier: false,
      erreur: null,
      saisieRefusee: null,
    });
    envoyerApercu([], cle);
  }

  function ajouterDiapositive(analyse: string) {
    const chemins = Object.keys(apercu?.possibles.diapositives ?? {});
    const vers = versApres(chemins, diapositiveAffichee?.chemin ?? null);
    if (vers !== null) changer({ type: "ajouter", analyse, vers });
  }

  // Publie l'édition en cours en une seule version, puis quitte le mode.
  async function publier() {
    if (!editionCourante) return;
    const changements = editionCourante.changements;
    setEdition((e) => (e?.cle === cle ? { ...e, occupe: true, erreur: null } : e));
    try {
      const nouvelle = await publierEdition(projet, fiche.support, version, changements);
      quitterEdition();
      onPublie(nouvelle);
    } catch (echec) {
      setEdition((e) =>
        e?.cle === cle ? { ...e, occupe: false, aPublier: false, erreur: messageErreur(echec) } : e,
      );
    }
  }

  // Le clic sur « Publier » qui quitte un texte ouvert arrive pendant l'aperçu de ce texte : il est
  // retenu (`aPublier`) et la publication part une fois l'aperçu accepté. Un refus l'oublie.
  const publicationPrete = editionCourante?.aPublier === true && !editionCourante.occupe;
  const surPublicationPrete = useEffectEvent(() => void publier());
  useEffect(() => {
    if (publicationPrete) surPublicationPrete();
  }, [publicationPrete]);

  function ouvrirPreuves() {
    avecConfirmationSortie(() => {
      quitterEdition();
      setComparaison(null);
      setPreuvesDemandees(cle);
      setOnglet("preuves");
    });
  }

  function ouvrirDiaporama() {
    setComparaison(null);
    setOnglet("diaporama");
  }

  function ouvrirCompteRendu() {
    avecConfirmationSortie(() => {
      quitterEdition();
      setComparaison(null);
      setOnglet("compte_rendu");
    });
  }

  const onglets: {
    id: OngletSupport;
    ref: RefObject<HTMLButtonElement | null>;
    ouvrir: () => void;
  }[] = [
    { id: "diaporama", ref: ongletDiaporamaRef, ouvrir: ouvrirDiaporama },
    ...(sansPages
      ? []
      : [{ id: "compte_rendu" as const, ref: ongletCompteRenduRef, ouvrir: ouvrirCompteRendu }]),
    { id: "preuves", ref: ongletPreuvesRef, ouvrir: ouvrirPreuves },
  ];

  function choisirVersion(numero: number) {
    if (numero === version && !enComparaison) return;
    avecConfirmationSortie(() => {
      quitterEdition();
      setComparaison(null);
      setErreurAction(null);
      onVersion(numero);
    });
  }

  function ouvrirComparaison(autreVersion: number) {
    avecConfirmationSortie(() => {
      quitterEdition();
      setErreurAction(null);
      setOnglet("diaporama");
      const versionA = Math.min(autreVersion, version);
      const versionB = Math.max(autreVersion, version);
      setComparaison({ cleSupport, versionA, versionB });
    });
  }

  async function restaurer() {
    // Comme un rejeu : quittée au départ, une édition ouverte à la fin a commencé depuis, et reste.
    quitterEdition();
    setOccupeAction(true);
    setErreurAction(null);
    try {
      const nouvelle = await restaurerVersion(projet, fiche.support, version);
      setComparaison(null);
      onRejoue(nouvelle);
    } catch (e) {
      setErreurAction(messageErreur(e));
    } finally {
      setOccupeAction(false);
    }
  }

  async function telechargerMethode() {
    setOccupeAction(true);
    setErreurAction(null);
    try {
      const markdown = await exporterMethode(projet, fiche.support, version);
      telechargerFichier(
        markdown,
        `${fiche.support}-v${version}-methode.md`,
        "text/markdown;charset=utf-8",
      );
    } catch (e) {
      setErreurAction(messageErreur(e));
    } finally {
      setOccupeAction(false);
    }
  }

  // Spec 55 : l'export est fait par l'interface, depuis le support lu (données déjà masquées).
  async function exporter(format: "html" | "pdf") {
    if (courante.etat !== "pret") return;
    const { support, logo } = courante;
    // Spec 93 : l'export suit l'onglet affiché.
    const pagination = enCompteRendu ? (support.compte_rendu?.[choixPages] ?? null) : null;
    setOccupeAction(true);
    setErreurAction(null);
    try {
      if (format === "html") await exporterDiaporamaHtml(support, logo, pagination);
      else await imprimerPdf(support, logo, pagination);
    } catch (e) {
      setErreurAction(messageErreur(e));
    } finally {
      setOccupeAction(false);
    }
  }

  async function lancerRejeu(automatisationId: string, corrections: Record<string, string> = {}) {
    // Quittée au départ : une édition ouverte à la fin a commencé depuis, et reste.
    quitterEdition();
    setOccupeAction(true);
    setErreurAction(null);
    setArretRejeu(null);
    try {
      const resultat = await rejouer(projet, automatisationId, corrections);
      onAutomatise();
      if (resultat.etat === "publie") {
        setComparaison(null);
        onRejoue(resultat.fiche);
      } else {
        setArretRejeu({ automatisation: automatisationId, resultat });
      }
    } catch (e) {
      setErreurAction(messageErreur(e));
    } finally {
      setOccupeAction(false);
    }
  }

  const changerDiapositive = useCallback(
    (chemin: string) => setVue({ cle: cleSupport, chemin }),
    [cleSupport],
  );

  function basculerEdition() {
    if (enEdition) avecConfirmationSortie(quitterEdition);
    else commencerEdition();
  }

  // Spec 52 : une remarque ouvre l'édition sur la diapositive de son texte (rien ne s'applique
  // seul ; spec 89, le texte se modifie en place) ou le diaporama sur sa diapositive.
  function modifierTexteRemarque(remarque: RemarqueRelecture) {
    if (textes === null) return;
    const chemin = supportAffiche
      ? diapositiveDuTexte(remarque.chemin, supportAffiche.diapositives)
      : null;
    if (chemin !== null) setVue({ cle: cleSupport, chemin });
    if (!enEdition) commencerEdition();
  }

  function allerDiapositiveRemarque(remarque: RemarqueRelecture) {
    const cible = cibleEditionRemarque(remarque);
    const chemin =
      (supportAffiche ? diapositiveDuTexte(cible.chemin, supportAffiche.diapositives) : null) ??
      cible.diapositive;
    if (chemin !== null) setVue({ cle: cleSupport, chemin });
    setComparaison(null);
    setOnglet("diaporama");
  }

  // Action demandée par une suite ou la palette : exécutée ici, que les contrôles soient affichés
  // ou repliés dans le menu « … ». Elle attend le chargement du support, puis se déclare traitée.
  const textesCharges = textesLus?.cle === cle;
  const traiterAction = useEffectEvent(() => {
    if (!actionDemandee) return;
    const decision = decisionAction(actionDemandee.action, {
      lecturePrete: courante.etat === "pret",
      textesCharges,
      textesDisponibles: textes !== null,
      enEdition,
      onglet,
      enComparaison: enComparaison !== null,
      aAvertissements: aDesReserves || Boolean(nonVerifies),
    });
    if (decision === "attendre") return;
    if (decision === "executer") {
      switch (actionDemandee.action) {
        case "modifier_textes":
          basculerEdition();
          break;
        case "voir_preuves":
          ouvrirPreuves();
          break;
        case "automatiser":
          setAutomatiser(true);
          break;
        case "voir_a_verifier":
          blocAvertissements.current?.scrollIntoView({ block: "center" });
          break;
        case "plein_ecran":
          if (onglet !== "diaporama") {
            // Le diaporama n'est pas monté : l'action, gardée, est reprise sur son onglet.
            ouvrirDiaporama();
            return;
          }
          diaporama.current?.pleinEcran();
          break;
      }
    }
    onActionTraitee?.();
  });
  const actionEnCours = actionDemandee?.n;
  const etatLecture = courante.etat;
  useEffect(() => {
    if (actionEnCours === undefined) return;
    // Après le rendu en cours : l'action change l'état du panneau.
    const image = window.requestAnimationFrame(traiterAction);
    return () => window.cancelAnimationFrame(image);
  }, [actionEnCours, etatLecture, textesCharges, enEdition, onglet, enComparaison]);

  const versionsMenu = Array.from({ length: versions }, (_, i) => versions - i);
  // Spec 49 : sous 560 px de panneau, les actions passent dans un menu « … ».
  const repartition = repartirEnTeteSupport<ActionEnTete>(largeurPanneau, [
    "exporter_html",
    "exporter_pdf",
    "exporter_methode",
    ...(textes !== null ? (["modifier", "automatiser"] as const) : []),
  ]);
  const itemsMenu: Record<ActionEnTete, ItemMenuEnTete> = {
    exporter_html: {
      id: "exporter_html",
      libelle: enCompteRendu ? "Exporter le compte rendu (HTML)" : "Exporter le diaporama (HTML)",
      icone: <FileCode2 aria-hidden className="size-3.5 shrink-0 text-mute" />,
      disabled: courante.etat !== "pret" || occupeAction,
      onSelect: () => void exporter("html"),
    },
    exporter_pdf: {
      id: "exporter_pdf",
      libelle: "Exporter en PDF",
      icone: <Printer aria-hidden className="size-3.5 shrink-0 text-mute" />,
      disabled: courante.etat !== "pret" || occupeAction,
      onSelect: () => void exporter("pdf"),
    },
    exporter_methode: {
      id: "exporter_methode",
      libelle: "Exporter la méthode (Markdown)",
      icone: <FileText aria-hidden className="size-3.5 shrink-0 text-mute" />,
      disabled: occupeAction,
      onSelect: () => void telechargerMethode(),
    },
    modifier: {
      id: "modifier",
      libelle: enEdition ? "Quitter l'édition" : "Modifier",
      icone: <Pencil aria-hidden className="size-3.5 shrink-0 text-mute" />,
      disabled: courante.etat !== "pret" || enComparaison !== null,
      onSelect: basculerEdition,
    },
    automatiser: {
      id: "automatiser",
      libelle: "Automatiser",
      icone: <RefreshCw aria-hidden className="size-3.5 shrink-0 text-mute" />,
      onSelect: () => setAutomatiser(true),
    },
  };

  return (
    <aside aria-label="Support" className="flex h-full flex-col border-l border-hairline bg-canvas">
      <header className="flex flex-wrap items-center gap-2 border-b border-hairline p-3">
        <div className="flex basis-full items-center gap-2">
          <h2 className="min-w-0 flex-1 truncate text-body-sm-strong text-ink" title={fiche.titre}>
            {fiche.titre}
          </h2>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label="Fermer le support"
            onClick={onFermer}
          >
            <X aria-hidden />
          </Button>
        </div>
        <div className="flex basis-full flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={ouvrirPreuves}
            aria-label={`${texteConfiance} : ouvrir les preuves`}
            className={classes(
              "inline-flex items-center gap-1.5 rounded-sm border border-hairline px-2 py-1 text-caption",
              styleBadgeConfiance(chargementBadge ? undefined : ficheBadge.confiance),
              focusRing,
            )}
          >
            <IconeConfiance confiance={chargementBadge ? undefined : ficheBadge.confiance} />
            <span>{texteConfiance}</span>
          </button>
          <AvisSupport projet={projet} support={fiche.support} version={version} />
        </div>

        {bandeauRejeu ? (
          <div
            role="status"
            className="flex basis-full flex-wrap items-center justify-between gap-2 rounded-sm border border-hairline bg-canvas-soft px-2.5 py-1.5 text-caption"
          >
            <span className="text-ink">{bandeauRejeu.texte}</span>
            {bandeauRejeu.rejouable ? (
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={occupeAction}
                onClick={() =>
                  avecConfirmationSortie(() => void lancerRejeu(bandeauRejeu.automatisationId))
                }
              >
                <Play aria-hidden />
                Rejouer
              </Button>
            ) : (
              <span className="inline-flex items-center gap-1 text-warning-deep">
                <TriangleAlert aria-hidden className="size-3.5 shrink-0" />
                <span>{bandeauRejeu.raisonBlocage}</span>
              </span>
            )}
          </div>
        ) : null}

        <DropdownMenu.Root onOpenChange={(ouvert) => ouvert && chargerInfosVersions()}>
          <DropdownMenu.Trigger asChild>
            <Button
              ref={boutonVersionsRef}
              type="button"
              variant="outline"
              size="sm"
              aria-label={`Version du support : ${libelleVersion(ficheRegardee)}`}
            >
              <History aria-hidden />
              <span>{libelleVersion(ficheRegardee)}</span>
              <ChevronDown aria-hidden />
            </Button>
          </DropdownMenu.Trigger>
          <DropdownMenuContent
            className={CLASSE_MENU}
            onCloseAutoFocus={(event) => {
              const suite = suiteMenu.current;
              if (!suite) return;
              suiteMenu.current = null;
              event.preventDefault();
              suite();
            }}
          >
            <DropdownMenu.Label className="px-2 py-1 text-caption text-mute">
              Versions
            </DropdownMenu.Label>
            {versionsMenu.map((n) => {
              const ficheMenu = ficheParVersion.get(n) ?? {
                support: fiche.support,
                version: n,
                titre: fiche.titre,
                diapositives: fiche.diapositives,
                avertissements: [],
              };
              const entree = entreeMenuVersion(ficheMenu);
              const connus = avertissementsConnus(ficheMenu, n === versions);
              const couranteVersion = n === version;
              return (
                <DropdownMenu.Item
                  key={n}
                  onSelect={() => {
                    suiteMenu.current = () => choisirVersion(n);
                  }}
                  className={classes(CLASSE_ITEM_MENU, "items-start")}
                >
                  <Check
                    aria-hidden
                    className={classes(
                      "mt-0.5 size-3.5 shrink-0",
                      couranteVersion ? "opacity-100" : "opacity-0",
                    )}
                  />
                  <span className="grid min-w-0 flex-1 gap-0.5">
                    <span className="truncate font-medium text-ink">{entree.libelle}</span>
                    <span className="text-caption text-mute">
                      {entree.confiance} ·{" "}
                      {connus
                        ? `${entree.nbAvertissements} ${entree.nbAvertissements > 1 ? "réserves" : "réserve"}`
                        : "réserves inconnues"}
                    </span>
                  </span>
                </DropdownMenu.Item>
              );
            })}

            {versions > 1 ? (
              <>
                <DropdownMenu.Separator className="my-1 h-px bg-hairline" />
                <DropdownMenu.Label className="px-2 py-1 text-caption text-mute">
                  Comparer à
                </DropdownMenu.Label>
                {versionsMenu
                  .filter((n) => n !== version)
                  .map((n) => (
                    <DropdownMenu.Item
                      key={`comparer-${n}`}
                      onSelect={() => {
                        suiteMenu.current = () => ouvrirComparaison(n);
                      }}
                      className={CLASSE_ITEM_MENU}
                    >
                      <Columns2 aria-hidden className="size-3.5 shrink-0 text-mute" />
                      <span>
                        Comparer à {libelleVersion(ficheParVersion.get(n) ?? { version: n })}
                      </span>
                    </DropdownMenu.Item>
                  ))}
              </>
            ) : null}

            {textes !== null && version < versions ? (
              <>
                <DropdownMenu.Separator className="my-1 h-px bg-hairline" />
                <DropdownMenu.Item
                  disabled={occupeAction}
                  onSelect={() => {
                    suiteMenu.current = () => setConfirmerRestauration(true);
                  }}
                  className={CLASSE_ITEM_MENU}
                >
                  <RotateCcw aria-hidden className="size-3.5 shrink-0 text-mute" />
                  <span>Restaurer cette version (v{version})</span>
                </DropdownMenu.Item>
              </>
            ) : null}
          </DropdownMenuContent>
        </DropdownMenu.Root>

        {repartition.menuVisible ? (
          <MenuActionsEnTete items={repartition.dansMenu.map((id) => itemsMenu[id])} />
        ) : null}
        {repartition.compact ? null : (
          <>
            <DropdownMenu.Root>
              <DropdownMenu.Trigger asChild>
                <Button type="button" variant="outline" size="sm" disabled={occupeAction}>
                  <Download aria-hidden />
                  <span>Exporter</span>
                  <ChevronDown aria-hidden />
                </Button>
              </DropdownMenu.Trigger>
              <DropdownMenuContent className={CLASSE_MENU}>
                <DropdownMenu.Item
                  disabled={courante.etat !== "pret"}
                  onSelect={() => void exporter("html")}
                  className={CLASSE_ITEM_MENU}
                >
                  <FileCode2 aria-hidden className="size-3.5 shrink-0 text-mute" />
                  <span>{enCompteRendu ? "Compte rendu (HTML)" : "Diaporama (HTML)"}</span>
                </DropdownMenu.Item>
                <DropdownMenu.Item
                  disabled={courante.etat !== "pret"}
                  onSelect={() => void exporter("pdf")}
                  className={CLASSE_ITEM_MENU}
                >
                  <Printer aria-hidden className="size-3.5 shrink-0 text-mute" />
                  <span>{enCompteRendu ? "PDF (A4)" : "PDF"}</span>
                </DropdownMenu.Item>
                <DropdownMenu.Item
                  disabled={occupeAction}
                  onSelect={() => void telechargerMethode()}
                  className={CLASSE_ITEM_MENU}
                >
                  <FileText aria-hidden className="size-3.5 shrink-0 text-mute" />
                  <span>Méthode (Markdown)</span>
                </DropdownMenu.Item>
              </DropdownMenuContent>
            </DropdownMenu.Root>

            {textes !== null ? (
              <>
                <Button
                  type="button"
                  variant={enEdition ? "default" : "outline"}
                  size="sm"
                  aria-pressed={enEdition}
                  disabled={courante.etat !== "pret" || enComparaison !== null}
                  onClick={basculerEdition}
                >
                  <Pencil aria-hidden />
                  Modifier
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => setAutomatiser(true)}
                >
                  <RefreshCw aria-hidden />
                  Automatiser
                </Button>
              </>
            ) : null}
          </>
        )}

        {erreurAction ? (
          <p role="alert" className="basis-full text-body-sm text-error-deep">
            {erreurAction}
          </p>
        ) : null}
      </header>

      {nouveau ? (
        <div
          role="status"
          className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline bg-canvas-soft px-3 py-1.5 text-body-sm text-ink"
        >
          <span className="min-w-0 truncate">
            Nouveau support : « {nouveau.titre} », version {nouveau.version}
          </span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => onOuvrirNouveau?.(nouveau)}
          >
            Ouvrir
          </Button>
        </div>
      ) : null}

      {arretRejeu ? (
        // Borné et défilant : ni l'action ni le diaporama ne sortent de la fenêtre. La marge de
        // défilement garde un champ atteint au clavier au-dessus de l'action, collée en bas.
        <div className="max-h-1/3 shrink-0 scroll-pb-16 overflow-y-auto overscroll-contain border-b border-hairline">
          <div className="p-3">
            <CompteRenduRejeu
              arret={arretRejeu}
              occupe={occupeAction}
              enPied
              onRejouerAvecCorrections={(id, corrections) =>
                avecConfirmationSortie(() => void lancerRejeu(id, corrections))
              }
              onFermer={() => setArretRejeu(null)}
            />
          </div>
        </div>
      ) : null}

      <div
        role="tablist"
        aria-label="Vues du support"
        onKeyDown={(event) => {
          if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
            event.preventDefault();
            const pas = event.key === "ArrowRight" ? 1 : -1;
            const rang = onglets.findIndex((o) => o.id === onglet);
            const suivant = onglets[(rang + pas + onglets.length) % onglets.length];
            suivant?.ouvrir();
            suivant?.ref.current?.focus();
          }
        }}
        className="flex items-center gap-1 border-b border-hairline bg-canvas-soft px-3 py-1.5"
      >
        {onglets.map(({ id, ref, ouvrir }) => (
          <button
            key={id}
            ref={ref}
            id={`onglet-support-${id}`}
            type="button"
            role="tab"
            aria-selected={onglet === id}
            aria-controls={`panneau-support-${id}`}
            tabIndex={onglet === id ? 0 : -1}
            onClick={ouvrir}
            className={classes(
              "rounded-sm px-2.5 py-1 text-body-sm-strong",
              onglet === id ? "bg-canvas text-ink shadow-level-1" : "text-body hover:text-ink",
              focusRing,
            )}
          >
            {LIBELLES_ONGLETS[id]}
          </button>
        ))}
      </div>

      {!enComparaison ? (
        <ReservesSupport alertes={alertes} nonVerifies={nonVerifies} blocRef={blocAvertissements} />
      ) : null}

      {enComparaison ? (
        // La comparaison est une vue du diaporama : elle occupe le panneau de l'onglet Diaporama.
        <div
          id="panneau-support-diaporama"
          role="tabpanel"
          aria-labelledby="onglet-support-diaporama"
          className="grid min-h-0 flex-1"
        >
          <ComparaisonSupport
            projet={projet}
            support={fiche.support}
            titre={fiche.titre}
            versionA={enComparaison.versionA}
            versionB={enComparaison.versionB}
            libelleA={libelleVersion(
              ficheParVersion.get(enComparaison.versionA) ?? { version: enComparaison.versionA },
            )}
            libelleB={libelleVersion(
              ficheParVersion.get(enComparaison.versionB) ?? { version: enComparaison.versionB },
            )}
            onFermer={() => {
              setComparaison(null);
              boutonVersionsRef.current?.focus();
            }}
          />
        </div>
      ) : onglet === "preuves" ? (
        <div
          id="panneau-support-preuves"
          role="tabpanel"
          aria-labelledby="onglet-support-preuves"
          className="grid min-h-0 flex-1"
        >
          <VoletPreuves
            lecture={lecturePreuves}
            projet={projet}
            onOuvrirParametres={onOuvrirParametres}
            relecture={{
              support: fiche.support,
              version,
              etatTextes: etatDesTextes,
              onAllerDiapositive: allerDiapositiveRemarque,
              onModifierTexte: modifierTexteRemarque,
            }}
          />
        </div>
      ) : onglet === "compte_rendu" && courante.etat !== "erreur" ? (
        <div
          id="panneau-support-compte_rendu"
          role="tabpanel"
          aria-labelledby="onglet-support-compte_rendu"
          className="min-h-0 flex-1"
        >
          {compteRenduAffiche ? (
            <CompteRendu
              support={compteRenduAffiche}
              logo={logoAffiche}
              choix={choixPages}
              onChoix={(choix) => setPagesChoisies({ cle, choix })}
            />
          ) : (
            <p role="status" className="p-4 text-body-sm text-mute">
              Lecture du support
            </p>
          )}
        </div>
      ) : (
        <div
          id="panneau-support-diaporama"
          role="tabpanel"
          aria-labelledby="onglet-support-diaporama"
          // Les variantes `@[42rem]` lisent la largeur d'un ancêtre : le conteneur est à part.
          className="@container min-h-0 flex-1"
        >
          <div
            className={
              enEdition
                ? "grid h-full grid-cols-1 grid-rows-[minmax(16rem,1fr)_minmax(14rem,1fr)] @[42rem]:grid-cols-[minmax(0,1fr)_18rem] @[42rem]:grid-rows-1"
                : "h-full"
            }
          >
            {courante.etat !== "erreur" && supportAffiche ? (
              // Le support est une donnée dessinée par React : tout texte reste du texte.
              <Diaporama
                ref={diaporama}
                support={supportAffiche}
                logo={logoAffiche}
                chemin={cheminAffiche}
                onChemin={changerDiapositive}
                edition={editionAuClic}
                deplacement={deplacement}
                // Les textes à revoir prennent la place de la pellicule, pas celle de la diapositive.
                pellicule={arretRejeu?.resultat.etat !== "textes_a_revoir"}
                controles={
                  apercu ? (
                    <MenusComposition
                      diapositive={diapositiveAffichee}
                      possibles={apercu.possibles}
                      occupe={editionCourante?.occupe ?? false}
                      onChangement={changer}
                    />
                  ) : null
                }
                className={classes(
                  "h-full min-h-0 p-3 transition-opacity duration-150 motion-reduce:transition-none",
                  // Une lecture longue se voit ; une lecture ordinaire (moins de 400 ms) ne clignote pas.
                  precedente !== null && "opacity-60 delay-400",
                )}
              />
            ) : courante.etat === "erreur" ? (
              <div className="grid content-start justify-items-start gap-3 p-4">
                <p role="alert" className="text-body-sm text-error-deep">
                  {courante.message}
                </p>
                {courante.ancienMoteur && textes !== null ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={occupeAction}
                    onClick={() => setConfirmerRestauration(true)}
                  >
                    <RotateCcw aria-hidden />
                    Restaurer cette version (v{version})
                  </Button>
                ) : null}
              </div>
            ) : (
              <p role="status" className="p-4 text-body-sm text-mute">
                Lecture du support
              </p>
            )}
            {enEdition && editionCourante ? (
              <EditionMiseEnScene
                changements={editionCourante.changements}
                apercu={apercu}
                diapositive={diapositiveAffichee}
                occupe={editionCourante.occupe}
                aPublier={editionCourante.aPublier}
                erreur={editionCourante.erreur}
                onChangement={changer}
                onAjouter={ajouterDiapositive}
                onRetourArriere={() => envoyerApercu(retourArriere(listeProposee.current), cle)}
                onAnnuler={() => avecConfirmationSortie(quitterEdition)}
                onPublier={() => setEdition((e) => (e?.cle === cle ? { ...e, aPublier: true } : e))}
              />
            ) : null}
          </div>
        </div>
      )}

      <AlertDialog
        open={actionEnAttente !== null}
        onOpenChange={(ouvert) => {
          if (!ouvert) setActionEnAttente(null);
        }}
      >
        <AlertDialogContent {...retourFocus}>
          <AlertDialogHeader>
            <AlertDialogTitle>Quitter l'édition en cours ?</AlertDialogTitle>
            <AlertDialogDescription>
              Tu as des changements non publiés. Si tu quittes maintenant, ils seront perdus.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Continuer l'édition</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const action = actionEnAttente;
                setActionEnAttente(null);
                quitterEdition();
                action?.();
              }}
            >
              Quitter sans publier
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={confirmerRestauration} onOpenChange={setConfirmerRestauration}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Restaurer la version {version} ?</AlertDialogTitle>
            <AlertDialogDescription>
              Cela publie une nouvelle version avec la demande, les textes et les données de la
              version {version}. Aucune version n'est effacée.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction onClick={() => avecConfirmationSortie(() => void restaurer())}>
              Restaurer
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {automatiser ? (
        <Automatiser
          open
          onOpenChange={setAutomatiser}
          projet={projet}
          support={fiche.support}
          version={version}
          titre={fiche.titre}
          onCree={onAutomatise}
          onVoirAutomatisations={
            onOuvrirParametres
              ? () => {
                  // La fenêtre de création se ferme avant que les Paramètres s'ouvrent.
                  setAutomatiser(false);
                  onOuvrirParametres(LIENS_DIRECTS.automatisationCreee);
                }
              : undefined
          }
        />
      ) : null}
    </aside>
  );
}
