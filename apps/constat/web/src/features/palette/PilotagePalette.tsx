// Spec 43 : chef d'orchestre monté une fois dans `App.tsx`.
// Branche les raccourcis globaux (registre unique), la palette de commandes (`⌘K`), la boîte
// d'aide (`?`), le cycle `F6` / `⇧F6` sur les quatre zones accessibles et le suivi des dix
// derniers objets ouverts dans `etatInterface`.
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { flushSync } from "react-dom";
import { ouvrirSelecteurDepot } from "@/features/depot/pontDepot";
import { RUBRIQUES } from "@/features/parametres/Parametres";
import { STRUCTURE_RAIL } from "@/features/parametres/rail";
import { estMac, type OuvrirParametres } from "@/features/parametres/rubriques";
import type { ActionSupport } from "@/features/support/actionDemandee";
import type { Conversation } from "@/lib/conversations";
import { dialogueOuvertDansDom } from "@/lib/dialogues";
import { messageErreur } from "@/lib/ui";
import { exporterDiaporamaHtml } from "@/features/visionneuse/export";
import { useDernier } from "@/lib/useDernier";
import { enregistrerRecent, etatLocal, modifierEtatLocal } from "@/lib/etatInterface";
import {
  creerExempleRiche,
  lireSupport,
  listerSkills,
  type FicheProjet,
  type FicheSupport,
  type FicheTableau,
  type ProjetOuvert,
  type Skill,
} from "@/lib/projets";
import { AideRaccourcis } from "./AideRaccourcis";
import { BoitePalette } from "./BoitePalette";
import { creerControleurPalette, type EntreePalette, type EtatPalette } from "./palette";
import { abonnerEtatChat, lireActionsChat, lireEtatChat } from "./pontChat";
import {
  estDansUnChamp,
  NOMS_ZONES,
  resoudreRaccourci,
  zoneSuivante,
  type IdZone,
} from "./raccourcis";
import { commandesDisponibles, creerRegistre, type EtatCommandes } from "./registre";

export interface SupportActifPalette {
  fiche: FicheSupport;
  version: number;
  versions: number;
}

interface Props {
  projets: readonly FicheProjet[];
  projetId: string | null;
  ouvert: ProjetOuvert | null;
  conversations: readonly Conversation[];
  conversationCourante: string | null;
  support: SupportActifPalette | null;
  onChoisirProjet: (id: string) => void;
  /**
   * Un projet vient d'être créé depuis la palette : à lister et ouvrir, comme sur l'accueil.
   * `depart` : le projet ouvert au lancement ; s'il a changé, le nouveau est seulement annoncé.
   */
  onAdopter: (fiche: FicheProjet, depart: string | null) => void | Promise<void>;
  onOuvrirConversation: (fil: string | null) => void;
  onNouvelleConversation: () => void;
  onOuvrirSupport: (fiche: FicheSupport) => void;
  /** Le tableau de bord affiché (spec 112). */
  tableau: string | null;
  onOuvrirTableau: (fiche: FicheTableau) => void;
  onChangerVersionSupport: (version: number) => void;
  onFermerSupport: () => void;
  onOuvrirParametres: OuvrirParametres;
  onBasculerBarre: () => void;
  onDeplierBarre: () => void;
  /** Spec 69 : la barre montre la liste des projets (niveau 1), dépliée si elle était repliée. */
  onAllerAuxProjets: () => void;
  /** Action du support (plein écran, modifier les textes, preuves, automatiser) : il l'exécute. */
  onActionSupport: (action: ActionSupport) => void;
}

/** Commandes qui ouvrent une boîte : en plein écran, elle s'ouvrirait derrière le diaporama. */
const OUVRENT_UNE_BOITE = new Set(["palette.ouvrir", "parametres.ouvrir", "raccourcis.aide"]);

const FOCALISABLE =
  'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), a[href], [tabindex="0"]';

function idRubriqueParametres(idRail: string): string {
  return idRail === "usage-et-cout" ? "usage" : idRail;
}

function cliquerBoutonDans(conteneur: Element | null, texteOuLabel: string): boolean {
  if (!conteneur) return false;
  const cible = texteOuLabel.toLowerCase();
  const boutons = conteneur.querySelectorAll<HTMLElement>("button, [role='tab']");
  for (const bouton of boutons) {
    const label = bouton.getAttribute("aria-label")?.toLowerCase() ?? "";
    const texte = bouton.textContent?.trim().toLowerCase() ?? "";
    if (texte === cible || label.includes(cible)) {
      bouton.click();
      return true;
    }
  }
  return false;
}

const TABLEAU_DE_BORD = "Tableau de bord";

/** Les zones atteignables : un tableau de bord agrandi rend `inert` tout ce qu'il couvre. */
function elementsZones(): Record<IdZone, HTMLElement | null> {
  const zone = (selecteur: string) => {
    const element = document.querySelector<HTMLElement>(selecteur);
    return element?.closest("[inert]") ? null : element;
  };
  return {
    barre: zone('aside[aria-label="Projet"]'),
    conversation: zone('section[aria-label="Conversation"]'),
    saisie: zone('textarea[aria-label="Message"]'),
    // Un support ou un tableau de bord (spec 112), jamais les deux : la même zone.
    support: zone(`aside:is([aria-label="Support"], [aria-label="${TABLEAU_DE_BORD}"])`),
  };
}

function nomDeZone(id: IdZone, element: HTMLElement | null): string {
  return element?.getAttribute("aria-label") === TABLEAU_DE_BORD ? TABLEAU_DE_BORD : NOMS_ZONES[id];
}

function zoneDe(actif: Element | null, zones: Record<IdZone, HTMLElement | null>): IdZone | null {
  if (!actif) return null;
  if (zones.saisie && (actif === zones.saisie || zones.saisie.closest("form")?.contains(actif))) {
    return "saisie";
  }
  if (zones.barre?.contains(actif)) return "barre";
  if (zones.support?.contains(actif)) return "support";
  if (zones.conversation?.contains(actif)) return "conversation";
  return null;
}

function focaliserZone(zone: IdZone, zones: Record<IdZone, HTMLElement | null>): void {
  const element = zones[zone];
  if (!element) return;
  if (zone === "saisie") {
    element.focus();
    return;
  }
  // Le premier élément affiché : le niveau quitté de la barre (spec 69) reste là, `inert` et caché.
  // La saisie est dans la section de la conversation, mais c'est une zone à part.
  const saisie = zones.saisie?.closest("form");
  const premier = [...element.querySelectorAll<HTMLElement>(FOCALISABLE)].find(
    (e) =>
      e.closest("[inert], [hidden]") === null &&
      e.getClientRects().length > 0 &&
      !saisie?.contains(e),
  );
  if (premier) {
    premier.focus();
    return;
  }
  if (!element.hasAttribute("tabindex")) element.setAttribute("tabindex", "-1");
  element.focus();
}

function elementActif(): HTMLElement | null {
  const actif = document.activeElement;
  return actif instanceof HTMLElement && actif !== document.body ? actif : null;
}

/**
 * Lance la commande choisie dans la palette une fois sa boîte démontée : avant, la boîte
 * reprendrait tout focus posé ailleurs, puis le perdrait en se fermant.
 */
function creerLanceur() {
  let commande: (() => void) | null = null;
  // L'élément qui avait le focus à l'ouverture de la palette, jusqu'à la fin de la commande.
  let avant: HTMLElement | null = null;
  return {
    /** L'élément d'où part une commande, lancée de la palette ou par son raccourci. */
    depart: () => avant ?? elementActif(),
    paletteOuverte: () => {
      avant = elementActif();
    },
    choisir: (choisie: () => void) => {
      commande = choisie;
    },
    paletteDemontee: () => {
      // Rendu tout de suite : la boîte qu'ouvre une commande a alors pris le focus.
      if (commande) {
        flushSync(commande);
        window.requestAnimationFrame(() => {
          // La commande n'a rien fait du focus : il revient où il était, ou à la saisie.
          if (elementActif() === null)
            (avant?.isConnected ? avant : elementsZones().saisie)?.focus();
          avant = null;
        });
      } else {
        avant = null;
      }
      commande = null;
    },
  };
}

// Spec 55 : la page statique est construite par l'interface depuis le support lu.
function telechargerHtmlSupport(projet: string, support: string, version: number) {
  void lireSupport(projet, support, version)
    .then(({ support: lu, logo }) =>
      // Spec 93 : un compte rendu se télécharge en pages A4.
      exporterDiaporamaHtml(
        lu,
        logo,
        lu.mise_en_page?.forme === "compte_rendu" ? (lu.compte_rendu?.demandee ?? null) : null,
      ),
    )
    .catch(() => undefined);
}

export function PilotagePalette({
  projets,
  projetId,
  ouvert,
  conversations,
  conversationCourante,
  support,
  onChoisirProjet,
  onAdopter,
  onOuvrirConversation,
  onNouvelleConversation,
  onOuvrirSupport,
  tableau,
  onOuvrirTableau,
  onChangerVersionSupport,
  onFermerSupport,
  onOuvrirParametres,
  onBasculerBarre,
  onDeplierBarre,
  onAllerAuxProjets,
  onActionSupport,
}: Props) {
  const mac = useMemo(() => estMac(), []);
  // Les rappels du parent sont recréés à chaque rendu de `App` : on les lit au moment de l'appel,
  // pour que le registre et les entrées (donc l'écouteur clavier) restent stables.
  const rappels = useDernier({
    onChoisirProjet,
    onAdopter,
    onOuvrirConversation,
    onNouvelleConversation,
    onOuvrirSupport,
    onOuvrirTableau,
    onChangerVersionSupport,
    onFermerSupport,
    onBasculerBarre,
    onDeplierBarre,
    onAllerAuxProjets,
    onActionSupport,
    projetId,
    support,
  });
  const supportVersion = support?.version ?? 0;
  const supportVersions = support?.versions ?? 0;
  const supportAffiche = support !== null;
  const etatChat = useSyncExternalStore(abonnerEtatChat, lireEtatChat, lireEtatChat);

  const [controleur] = useState(creerControleurPalette);
  const [lanceur] = useState(creerLanceur);

  const [etatPalette, setEtatPalette] = useState<EtatPalette>({
    ouverte: false,
    requete: "",
    indexActif: 0,
  });
  const [aideOuverte, setAideOuverte] = useState(false);
  const [retourFocusAide, setRetourFocusAide] = useState<HTMLElement | null>(null);
  const [recents, setRecents] = useState<string[]>(() => etatLocal().recents);
  const [skills, setSkills] = useState<Skill[]>([]);
  const [annonceZone, setAnnonceZone] = useState<{ n: number; texte: string }>({
    n: 0,
    texte: "",
  });

  const noterRecent = useCallback((id: string) => {
    if (!id.trim()) return;
    modifierEtatLocal((etat) => enregistrerRecent(etat, id));
  }, []);

  // Mémorise les objets ouverts (projet, conversation, support) dans les dix récents du poste.
  useEffect(() => {
    if (projetId) noterRecent(`projet:${projetId}`);
  }, [projetId, noterRecent]);

  useEffect(() => {
    if (conversationCourante) noterRecent(`conversation:${conversationCourante}`);
  }, [conversationCourante, noterRecent]);

  useEffect(() => {
    if (support) noterRecent(`support:${support.fiche.support}`);
  }, [support, noterRecent]);

  useEffect(() => {
    if (tableau) noterRecent(`tableau:${tableau}`);
  }, [tableau, noterRecent]);

  // Relit les skills actifs à chaque ouverture de la palette (jamais par frappe) : ils se créent et
  // se coupent dans les Paramètres.
  const paletteOuverte = etatPalette.ouverte;
  useEffect(() => {
    if (!paletteOuverte) return;
    let annule = false;
    listerSkills(projetId)
      .then((liste) => {
        if (!annule) setSkills(liste.filter((s) => s.actif));
      })
      .catch(() => {
        if (!annule) setSkills([]);
      });
    return () => {
      annule = true;
    };
  }, [projetId, paletteOuverte]);

  const synchroniserPalette = useCallback(() => {
    setEtatPalette(controleur.etat());
  }, [controleur]);

  const ouvrirPalette = useCallback(() => {
    const actif = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const focusAvant = actif
      ? {
          focus: () => {
            // Attend que la modale Radix relâche son piège à focus avant de restaurer.
            window.requestAnimationFrame(() => {
              if (actif.isConnected) actif.focus();
            });
          },
        }
      : null;
    setRecents(etatLocal().recents);
    lanceur.paletteOuverte();
    controleur.ouvrir(focusAvant);
    synchroniserPalette();
  }, [controleur, lanceur, synchroniserPalette]);

  const fermerPalette = useCallback(() => {
    controleur.fermer();
    synchroniserPalette();
  }, [controleur, synchroniserPalette]);

  const saisirPalette = useCallback(
    (requete: string) => {
      controleur.saisir(requete);
      synchroniserPalette();
    },
    [controleur, synchroniserPalette],
  );

  const deplacerPalette = useCallback(
    (delta: 1 | -1, total: number) => {
      controleur.deplacer(delta, total);
      synchroniserPalette();
    },
    [controleur, synchroniserPalette],
  );

  // Le survol règle l'index du contrôleur : Entrée lance la ligne surlignée.
  const choisirIndexPalette = useCallback(
    (index: number, total: number) => {
      if (controleur.etat().indexActif === index) return;
      controleur.definirIndex(index, total);
      synchroniserPalette();
    },
    [controleur, synchroniserPalette],
  );

  const validerPalette = useCallback(
    (ordreAffiche: readonly EntreePalette[], indexExplicite?: number) => {
      if (indexExplicite !== undefined) {
        controleur.definirIndex(indexExplicite, ordreAffiche.length);
      }
      controleur.valider(
        ordreAffiche.map((entree) => ({ ...entree, lancer: () => lanceur.choisir(entree.lancer) })),
      );
      synchroniserPalette();
    },
    [controleur, lanceur, synchroniserPalette],
  );

  const naviguerZone = useCallback(
    (direction: "suivante" | "precedente") => {
      const zones = elementsZones();
      const presentes = (Object.keys(zones) as IdZone[]).filter((z) => zones[z] !== null);
      const cible = zoneSuivante(zoneDe(lanceur.depart(), zones), presentes, direction);
      if (!cible) return;
      focaliserZone(cible, zones);
      // Annoncée seulement si le focus y est vraiment.
      if (!zones[cible]?.contains(document.activeElement)) return;
      setAnnonceZone((prev) => ({ n: prev.n + 1, texte: nomDeZone(cible, zones[cible]) }));
    },
    [lanceur],
  );

  const etatCommandes: EtatCommandes = useMemo(
    () => ({
      projetOuvert: projetId !== null,
      supportAffiche,
      tourEnCours: etatChat.tourEnCours,
      fileNonVide: etatChat.fileNonVide,
      aDernierMessage: etatChat.aDernierMessage,
      versionSupport: supportVersion,
      nombreVersionsSupport: supportVersions,
      paletteOuverte: etatPalette.ouverte,
    }),
    [projetId, supportAffiche, supportVersion, supportVersions, etatChat, etatPalette.ouverte],
  );

  const registre = useMemo(
    () =>
      creerRegistre({
        "palette.ouvrir": ouvrirPalette,
        "parametres.ouvrir": () => onOuvrirParametres(),
        "raccourcis.aide": () => {
          setRetourFocusAide(lanceur.depart());
          setAideOuverte(true);
        },
        "navigation.zoneSuivante": () => naviguerZone("suivante"),
        "navigation.zonePrecedente": () => naviguerZone("precedente"),
        "navigation.projets": () => rappels().onAllerAuxProjets(),
        "projet.nouveau": () => {
          // « Nouveau projet » est au niveau 1 de la barre (spec 69).
          rappels().onAllerAuxProjets();
          window.requestAnimationFrame(() => {
            const barre = document.querySelector('aside[aria-label="Projet"]');
            const champ = barre?.querySelector<HTMLInputElement>(
              'input[aria-label="Nom du projet"]',
            );
            if (champ) {
              champ.focus();
              return;
            }
            cliquerBoutonDans(barre, "Nouveau projet");
          });
        },
        // Spec 84 : sur l'accueil, le bouton montre déjà progression et erreur ; sinon on annonce.
        "projet.exempleRiche": () => {
          // Attribut stable : pendant la création, le libellé du bouton devient la progression.
          const bouton = document.querySelector<HTMLButtonElement>("button[data-exemple-riche]");
          if (bouton) {
            if (bouton.disabled) {
              setAnnonceZone((prev) => ({
                n: prev.n + 1,
                texte:
                  "Exemple riche indisponible : une création est en cours ou le poste n'est pas prêt.",
              }));
            } else {
              bouton.click();
            }
            return;
          }
          const annoncer = (texte: string) => setAnnonceZone((prev) => ({ n: prev.n + 1, texte }));
          annoncer("Génération des données…");
          const { projetId: depart } = rappels();
          void creerExempleRiche(annoncer)
            .then((fiche) => rappels().onAdopter(fiche, depart))
            .catch((e: unknown) =>
              annoncer(`Création de l'exemple riche impossible : ${messageErreur(e)}`),
            );
        },
        // Le champ fichier est unique, tenu par `DepotFenetre` : il existe quel que soit l'état.
        "source.deposer": () => {
          if (!ouvrirSelecteurDepot()) onOuvrirParametres("donnees");
        },
        "document.deposer": () => onOuvrirParametres("connaissances"),
        "conversation.nouvelle": () => rappels().onNouvelleConversation(),
        "conversation.arreter": () => lireActionsChat()?.arreter(),
        "conversation.envoyerFile": () => lireActionsChat()?.envoyerFile(),
        "conversation.reprendreDernier": () => lireActionsChat()?.reprendreDernier(),
        // Le support exécute lui-même ces actions : les contrôles peuvent être repliés dans « … ».
        "support.pleinEcran": () => rappels().onActionSupport("plein_ecran"),
        "support.telecharger": () => {
          const { projetId: projet, support: ouvertSupport } = rappels();
          if (projet && ouvertSupport) {
            telechargerHtmlSupport(projet, ouvertSupport.fiche.support, ouvertSupport.version);
          }
        },
        "support.modifierTextes": () => rappels().onActionSupport("modifier_textes"),
        "support.preuves": () => rappels().onActionSupport("voir_preuves"),
        "support.automatiser": () => rappels().onActionSupport("automatiser"),
        "support.versionPrecedente": () => {
          const { support: s, onChangerVersionSupport: changer } = rappels();
          if (s && s.version > 1) changer(s.version - 1);
        },
        "support.versionSuivante": () => {
          const { support: s, onChangerVersionSupport: changer } = rappels();
          if (s && s.version < s.versions) changer(s.version + 1);
        },
        "affichage.replierBarre": () => rappels().onBasculerBarre(),
        "affichage.replierPanneau": () => rappels().onFermerSupport(),
        "affichage.basculerEtapes": () => {
          modifierEtatLocal((etat) => ({
            ...etat,
            affichageEtapes: etat.affichageEtapes === "tout" ? "resumer" : "tout",
          }));
          lireActionsChat()?.basculerEtapes();
        },
      }),
    [lanceur, ouvrirPalette, onOuvrirParametres, naviguerZone, rappels],
  );

  // Écouteur global des raccourcis clavier, piloté par le registre unique.
  useEffect(() => {
    function surTouche(event: KeyboardEvent) {
      const cible = resoudreRaccourci(registre, event, {
        mac,
        dansUnChamp: estDansUnChamp(event.target instanceof HTMLElement ? event.target : null),
        dialogueOuvert: dialogueOuvertDansDom(),
        etat: etatCommandes,
      });
      if (!cible) return;
      event.preventDefault();
      if (document.fullscreenElement && OUVRENT_UNE_BOITE.has(cible.id)) return;
      cible.lancer();
    }
    window.addEventListener("keydown", surTouche);
    return () => window.removeEventListener("keydown", surTouche);
  }, [registre, mac, etatCommandes]);

  // Construit les entrées de la palette à partir des seules données déjà chargées (zéro requête par frappe).
  const entreesPalette = useMemo<EntreePalette[]>(() => {
    const liste: EntreePalette[] = [];

    for (const cmd of commandesDisponibles(registre, etatCommandes)) {
      liste.push({
        id: cmd.id,
        libelle: cmd.libelle,
        groupe: cmd.groupe,
        categorie: "commande",
        motsCles: cmd.motsCles,
        raccourci: cmd.raccourci,
        lancer: cmd.lancer,
      });
    }

    if (projetId) {
      for (const skill of skills) {
        liste.push({
          id: `skill:${skill.nom}`,
          libelle: `/${skill.nom}`,
          groupe: "Skills",
          categorie: "commande",
          motsCles: [skill.nom, skill.description, "skill"],
          raccourci: null,
          lancer: () => {
            noterRecent(`skill:${skill.nom}`);
            lireActionsChat()?.insererSkill(skill.nom);
          },
        });
      }
    }

    if (ouvert) {
      for (const conv of conversations) {
        liste.push({
          id: `conversation:${conv.id}`,
          libelle: conv.titre,
          groupe: "Conversation",
          categorie: "projet-ouvert",
          motsCles: ["conversation", "fil"],
          lancer: () => {
            noterRecent(`conversation:${conv.id}`);
            rappels().onOuvrirConversation(conv.id);
          },
        });
      }

      for (const fiche of ouvert.supports) {
        liste.push({
          id: `support:${fiche.support}`,
          libelle: fiche.titre,
          groupe: "Support",
          categorie: "projet-ouvert",
          motsCles: [fiche.support, "support", "diaporama"],
          lancer: () => {
            noterRecent(`support:${fiche.support}`);
            rappels().onOuvrirSupport(fiche);
          },
        });
      }

      for (const fiche of ouvert.tableaux_de_bord ?? []) {
        liste.push({
          id: `tableau:${fiche.tableau}`,
          libelle: fiche.titre,
          groupe: "Tableau de bord",
          categorie: "projet-ouvert",
          motsCles: ["tableau de bord", "dashboard"],
          lancer: () => {
            noterRecent(`tableau:${fiche.tableau}`);
            rappels().onOuvrirTableau(fiche);
          },
        });
      }

      for (const req of ouvert.certifiees ?? []) {
        liste.push({
          id: `analyse:${req.id}`,
          libelle: req.question || req.description || req.id,
          groupe: "Analyse",
          categorie: "projet-ouvert",
          motsCles: [req.id, req.description, "analyse", "requête certifiée"],
          lancer: () => {
            noterRecent(`analyse:${req.id}`);
            onOuvrirParametres("requetes-certifiees");
          },
        });
      }

      // Spec 71 : une source archivée n'est pas proposée.
      for (const source of ouvert.sources.filter((s) => s.archive !== true)) {
        liste.push({
          id: `source:${source.table}`,
          libelle: source.table,
          groupe: "Source",
          categorie: "projet-ouvert",
          motsCles: [source.fichier, "source", "table", "données"],
          lancer: () => {
            noterRecent(`source:${source.table}`);
            onOuvrirParametres("donnees", { source: source.table });
          },
        });
      }

      for (const doc of ouvert.documents ?? []) {
        liste.push({
          id: `document:${doc.id}`,
          libelle: doc.titre,
          groupe: "Document",
          categorie: "projet-ouvert",
          motsCles: [doc.id, ...doc.etiquettes, "document", "connaissances"],
          lancer: () => {
            noterRecent(`document:${doc.id}`);
            onOuvrirParametres("connaissances", { document: doc.id, passage: null });
          },
        });
      }

      for (const auto of ouvert.automatisations) {
        liste.push({
          id: `automatisation:${auto.id}`,
          libelle: auto.titre,
          groupe: "Automatisation",
          categorie: "projet-ouvert",
          motsCles: [auto.id, auto.support, "automatisation", "rejouer"],
          lancer: () => {
            noterRecent(`automatisation:${auto.id}`);
            onOuvrirParametres("automatisations");
          },
        });
      }
    }

    for (const rub of STRUCTURE_RAIL) {
      if (projetId === null && rub.groupe === "Projet") continue;
      const idCible = idRubriqueParametres(rub.id);
      liste.push({
        id: `rubrique:${idCible}`,
        libelle: rub.libelle,
        groupe: "Paramètres",
        categorie: "parametres",
        motsCles: [
          "paramètres",
          rub.intertitre,
          ...(RUBRIQUES.find((r) => r.id === idCible)?.motsCles ?? []),
        ],
        lancer: () => {
          noterRecent(`rubrique:${idCible}`);
          onOuvrirParametres(idCible);
        },
      });
    }

    for (const projet of projets) {
      if (projet.id === projetId) continue;
      liste.push({
        id: `projet:${projet.id}`,
        libelle: projet.nom,
        groupe: "Projet",
        categorie: "autre-projet",
        motsCles: [projet.id, "projet"],
        lancer: () => {
          noterRecent(`projet:${projet.id}`);
          rappels().onChoisirProjet(projet.id);
        },
      });
    }

    return liste;
  }, [
    registre,
    etatCommandes,
    projetId,
    skills,
    ouvert,
    conversations,
    projets,
    noterRecent,
    rappels,
    onOuvrirParametres,
  ]);

  return (
    <>
      <div role="status" aria-live="polite" aria-atomic="true" className="sr-only">
        <span key={annonceZone.n}>{annonceZone.texte}</span>
      </div>

      <BoitePalette
        open={etatPalette.ouverte}
        requete={etatPalette.requete}
        indexActif={etatPalette.indexActif}
        entrees={entreesPalette}
        recents={recents}
        mac={mac}
        onSaisir={saisirPalette}
        onDeplacer={deplacerPalette}
        onChoisirIndex={choisirIndexPalette}
        onValider={validerPalette}
        onFermer={fermerPalette}
        onDemontee={lanceur.paletteDemontee}
      />

      <AideRaccourcis
        open={aideOuverte}
        onOpenChange={setAideOuverte}
        retourFocus={retourFocusAide}
      />
    </>
  );
}
