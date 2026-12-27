import { useEffect, useRef, useState, type ComponentType, type RefObject } from "react";
import {
  ArrowLeft,
  BarChart3,
  BookText,
  Bot,
  Brain,
  CalendarClock,
  Cpu,
  Info,
  Keyboard,
  KeyRound,
  Layers,
  Library,
  Lock,
  Palette,
  Plug,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  Sigma,
  SlidersHorizontal,
  Sparkles,
  SunMoon,
  Table2,
  X,
  type LucideIcon,
} from "lucide-react";
import { RetourSuppression } from "@/components/ConfirmationSuppression";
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
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Marque } from "@/features/projets/Marque";
import type { FicheSupport, ProjetOuvert } from "@/lib/projets";
import { classes, focusRing } from "@/lib/ui";
import { ContexteGardeBrouillons } from "./ContexteBrouillons";
import { RubriqueAgents as VueAgents } from "./RubriqueAgents";
import { RubriqueApparence } from "./RubriqueApparence";
import { RubriqueAutomatisations as VueAutomatisations } from "./RubriqueAutomatisations";
import { RubriqueCles } from "./RubriqueCles";
import { RubriqueFournisseurs } from "./RubriqueFournisseurs";
import { RubriqueConfidentialite as VueConfidentialite } from "./RubriqueConfidentialite";
import { RubriqueConnaissances as VueConnaissances } from "./RubriqueConnaissances";
import { RubriqueContexte as VueContexte } from "./RubriqueContexte";
import { RubriqueDonnees as VueDonnees } from "./RubriqueDonnees";
import { RubriqueEvenements as VueEvenements } from "./RubriqueEvenements";
import { RubriqueGlossaire as VueGlossaire } from "./RubriqueGlossaire";
import { RubriqueJournal as VueJournal } from "./RubriqueJournal";
import { RubriqueMemoire as VueMemoire } from "./RubriqueMemoire";
import { RubriqueMetriques as VueMetriques } from "./RubriqueMetriques";
import { RubriqueModeles as VueModeles } from "./RubriqueModeles";
import { RubriqueRaccourcis } from "./RubriqueRaccourcis";
import { RubriqueRequetesCertifiees as VueRequetesCertifiees } from "./RubriqueRequetesCertifiees";
import { RubriqueSkills as VueSkills } from "./RubriqueSkills";
import { RubriqueUsage } from "./RubriqueUsage";
import { APropos } from "./Harnais";
import { General } from "./RubriqueGeneral";
import { creerGardeBrouillons, gererFermetureNavigateur } from "./gardeBrouillons";
import {
  actionClavierRail,
  entreeRechercheRail,
  sectionsDuRail,
  tabIndexRail,
  vueFenetreParametres,
} from "./rail";
import {
  lireRubriqueRetenue,
  retenirRubrique,
  rubriqueInitiale,
  rubriqueOuverte,
  estCibleDocument,
  type CibleParametres,
  rubriquesDisponibles,
  type IdRubrique,
  type RubriqueBase,
} from "./rubriques";

interface ContenuProps {
  /** Null sans projet ouvert : seules les rubriques du harnais sont alors affichées. */
  projet: ProjetOuvert | null;
  onChange: () => Promise<void>;
  /** Ouvre une version de support (après un rejeu) : la fenêtre se ferme. */
  onOuvrirSupport?: (fiche: FicheSupport) => void;
  /** Passage de document à montrer (rubrique Connaissances seulement). */
  cible?: CibleParametres | null;
  /** Ouvre une autre rubrique (lien vers Clés depuis Modèles). */
  onOuvrirRubrique?: (id: string) => void;
}

interface Rubrique extends RubriqueBase {
  id: IdRubrique;
  icone: LucideIcon;
  contenu: ComponentType<ContenuProps>;
}

// Le contenu d'une rubrique n'est monté que quand elle est affichée. La clé du projet
// réinitialise les brouillons quand on change de projet.
function RubriqueGlossaire({ projet, onChange }: ContenuProps) {
  if (!projet) return null;
  return <VueGlossaire key={projet.id} projet={projet} onChange={onChange} />;
}

function RubriqueDonnees({ projet, onChange, cible }: ContenuProps) {
  if (!projet) return null;
  const source = cible && "source" in cible ? cible.source : null;
  return <VueDonnees key={projet.id} projet={projet} onChange={onChange} source={source} />;
}

function RubriqueAutomatisations({ projet, onChange, onOuvrirSupport }: ContenuProps) {
  if (!projet) return null;
  return (
    <VueAutomatisations
      key={projet.id}
      projet={projet}
      onChange={onChange}
      onOuvrirSupport={onOuvrirSupport}
    />
  );
}

function RubriqueEvenements({ projet, onChange }: ContenuProps) {
  if (!projet) return null;
  return <VueEvenements key={projet.id} projet={projet} onChange={onChange} />;
}

function RubriqueMetriques({ projet, onChange }: ContenuProps) {
  if (!projet) return null;
  return <VueMetriques key={projet.id} projet={projet} onChange={onChange} />;
}

function RubriqueRequetesCertifiees({ projet, onChange }: ContenuProps) {
  if (!projet) return null;
  return <VueRequetesCertifiees key={projet.id} projet={projet} onChange={onChange} />;
}

function RubriqueConnaissances({ projet, onChange, cible }: ContenuProps) {
  if (!projet) return null;
  const passage = estCibleDocument(cible) ? cible : null;
  return (
    <VueConnaissances
      key={`${projet.id}:${passage?.document ?? ""}:${passage?.passage ?? ""}`}
      projet={projet}
      onChange={onChange}
      cible={passage}
    />
  );
}

function RubriqueSkills({ projet }: ContenuProps) {
  return <VueSkills key={projet?.id ?? "aucun"} projet={projet?.id ?? null} />;
}

function RubriqueAgents({ projet }: ContenuProps) {
  return <VueAgents key={projet?.id ?? "aucun"} projet={projet?.id ?? null} />;
}

function RubriqueMarque({ projet, onChange }: ContenuProps) {
  if (!projet) return null;
  return <Marque key={projet.id} projet={projet.id} marque={projet.marque} onChange={onChange} />;
}

function RubriqueMemoire({ projet, onChange }: ContenuProps) {
  if (!projet) return null;
  return <VueMemoire key={projet.id} projet={projet} onChange={onChange} />;
}

function RubriqueContexte({ projet }: ContenuProps) {
  if (!projet) return null;
  return <VueContexte key={projet.id} projet={projet} />;
}

function RubriqueJournal({ projet }: ContenuProps) {
  if (!projet) return null;
  return <VueJournal key={projet.id} projet={projet} />;
}

function RubriqueConfidentialite({ projet, onChange }: ContenuProps) {
  if (!projet) return null;
  return <VueConfidentialite key={projet.id} projet={projet} onChange={onChange} />;
}

function RubriqueModeles({ projet, onChange, onOuvrirRubrique }: ContenuProps) {
  return (
    <VueModeles
      key={projet?.id ?? "aucun"}
      projet={projet}
      onChange={onChange}
      onOuvrirRubrique={onOuvrirRubrique}
    />
  );
}

/** Specs 72 et 73 : un lien d'ailleurs ouvre la carte visée dépliée, ou la boîte d'ajout. */
function RubriqueFournisseursContenu({ cible }: ContenuProps) {
  const carte = cible && "fournisseur" in cible ? cible.fournisseur : null;
  const ajout = Boolean(cible && "ajout" in cible);
  return (
    <RubriqueFournisseurs
      key={`${carte ?? ""}:${ajout ? "ajout" : ""}`}
      carte={carte}
      ajout={ajout}
    />
  );
}

// Liste déclarée en données, dans l'ordre de la structure cible (spec 13) : une rubrique d'une
// spec suivante s'y ajoute d'une ligne, sans toucher au composant. La palette lit ses mots-clés.
export const RUBRIQUES: Rubrique[] = [
  {
    id: "donnees",
    libelle: "Données",
    icone: Table2,
    groupe: "Projet",
    motsCles: ["contrat", "sources", "colonnes", "relations", "sensible", "unité", "odcs"],
    contenu: RubriqueDonnees,
  },
  {
    id: "glossaire",
    libelle: "Glossaire",
    icone: BookText,
    groupe: "Projet",
    motsCles: ["termes", "notes", "vocabulaire", "glossaire métier"],
    contenu: RubriqueGlossaire,
  },
  {
    id: "metriques",
    libelle: "Métriques",
    icone: Sigma,
    groupe: "Projet",
    motsCles: ["mesure", "expression", "formule", "kpi", "sql", "filtre", "synonymes"],
    contenu: RubriqueMetriques,
  },
  {
    id: "requetes-certifiees",
    libelle: "Requêtes certifiées",
    icone: ShieldCheck,
    groupe: "Projet",
    motsCles: ["certifier", "sql", "analyses", "référence", "relancer", "cassée"],
    contenu: RubriqueRequetesCertifiees,
  },
  {
    id: "contexte-metier",
    libelle: "Contexte métier",
    icone: CalendarClock,
    groupe: "Projet",
    motsCles: ["événements", "evenements", "journal", "promotion", "panne", "dates"],
    contenu: RubriqueEvenements,
  },
  {
    id: "connaissances",
    libelle: "Connaissances",
    icone: Library,
    groupe: "Projet",
    motsCles: ["documents", "pdf", "pptx", "docx", "anciens supports", "notes", "mention"],
    contenu: RubriqueConnaissances,
  },
  {
    id: "marque",
    libelle: "Marque",
    icone: Palette,
    groupe: "Projet",
    motsCles: ["couleur", "logo", "police", "charte"],
    contenu: RubriqueMarque,
  },
  {
    id: "memoire",
    libelle: "Mémoire",
    icone: Brain,
    groupe: "Projet",
    motsCles: ["notes retenues"],
    contenu: RubriqueMemoire,
  },
  {
    id: "automatisations",
    libelle: "Automatisations",
    icone: RefreshCw,
    groupe: "Projet",
    motsCles: ["rejeu", "rejouer", "support rejouable", "sans modèle"],
    contenu: RubriqueAutomatisations,
  },
  {
    id: "contexte",
    libelle: "Contexte",
    icone: Layers,
    groupe: "Projet",
    motsCles: ["tête", "tete", "budget", "sections", "caractères", "tokens", "colonnes"],
    contenu: RubriqueContexte,
  },
  {
    id: "journal",
    libelle: "Journal",
    icone: ScrollText,
    groupe: "Projet",
    motsCles: [
      "corrections",
      "compteurs",
      "événements",
      "evenements",
      "cas témoin",
      "avis",
      "refus",
    ],
    contenu: RubriqueJournal,
  },
  {
    id: "confidentialite",
    libelle: "Confidentialité",
    icone: Lock,
    groupe: "Projet",
    motsCles: ["sensible", "local", "langsmith", "traces", "jev", "sorties", "confidentialité"],
    contenu: RubriqueConfidentialite,
  },
  {
    id: "general",
    libelle: "Général",
    icone: SlidersHorizontal,
    groupe: "Harnais",
    motsCles: [
      "modèle",
      "modèle par défaut",
      "budget",
      "tokens",
      "coût",
      "plafond",
      "plafonds",
      "seuils",
      "réglages",
      "réflexion",
      "délai",
      "config",
    ],
    contenu: General,
  },
  {
    id: "modeles",
    libelle: "Modèles",
    icone: Cpu,
    groupe: "Harnais",
    motsCles: [
      "manifeste",
      "prix",
      "capacités",
      "raisonnement",
      "connexions",
      "local",
      "ollama",
      "catalogue",
      "actif",
      "activer",
      "opus",
      "fable",
      "openrouter",
    ],
    contenu: RubriqueModeles,
  },
  {
    id: "fournisseurs",
    libelle: "Fournisseurs",
    icone: Plug,
    groupe: "Harnais",
    motsCles: [
      "clés",
      "clé",
      "api",
      "openrouter",
      "anthropic",
      "deepseek",
      "openai",
      "gemini",
      "mistral",
      "groq",
      "xai",
      "ollama",
      "lm studio",
      "compatible",
      "connexions",
      "trousseau",
      "tester",
    ],
    contenu: RubriqueFournisseursContenu,
  },
  {
    id: "cles",
    libelle: "Services",
    icone: KeyRound,
    groupe: "Harnais",
    motsCles: [
      "clés",
      "api",
      "secrets",
      "typesafe",
      "langsmith",
      "trousseau",
      "clé",
      "ajouter",
      "remplacer",
      "retirer",
    ],
    contenu: RubriqueCles,
  },
  {
    id: "usage",
    libelle: "Usage et coût",
    icone: BarChart3,
    groupe: "Harnais",
    motsCles: ["coût", "cout", "tokens", "cache", "facture", "période", "dépenses"],
    contenu: RubriqueUsage,
  },
  {
    id: "skills",
    libelle: "Skills",
    icone: Sparkles,
    groupe: "Harnais",
    motsCles: ["commandes", "slash", "méthode", "bilan", "comparer", "écarts", "synthèse"],
    contenu: RubriqueSkills,
  },
  {
    id: "agents",
    libelle: "Agents",
    icone: Bot,
    groupe: "Harnais",
    motsCles: ["assistant", "documenter", "outils", "modèle", "skill", "restreindre"],
    contenu: RubriqueAgents,
  },
  {
    id: "apparence",
    libelle: "Apparence",
    icone: SunMoon,
    groupe: "Harnais",
    motsCles: ["thème", "theme", "sombre", "clair", "système", "dark", "étapes", "notifications"],
    contenu: RubriqueApparence,
  },
  {
    id: "raccourcis",
    libelle: "Raccourcis",
    icone: Keyboard,
    groupe: "Harnais",
    motsCles: ["clavier", "touches", "palette", "aide", "raccourcis"],
    contenu: RubriqueRaccourcis,
  },
  {
    id: "a-propos",
    libelle: "À propos",
    icone: Info,
    groupe: "Harnais",
    motsCles: ["versions", "langgraph", "duckdb"],
    contenu: APropos,
  },
];

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Projet ouvert, ou null : seules les rubriques du harnais sont alors proposées. */
  projet: ProjetOuvert | null;
  onChange: () => Promise<void>;
  /** Ouvre une version de support après un rejeu réussi. */
  onOuvrirSupport?: (fiche: FicheSupport) => void;
  /** Reprend le focus à la fermeture si l'élément d'avant l'ouverture n'est plus là (la roue). */
  retourFocus: RefObject<HTMLElement | null>;
  /** Lien direct : rubrique sur laquelle ouvrir la fenêtre (inconnue ou absente : la première). */
  rubrique?: string | null;
  /** Passage de document à montrer dans Connaissances (spec 51). */
  cible?: CibleParametres | null;
  /** Ouverte par un raccourci ou la palette (spec 67) : ni entrée ni sortie animées. */
  parRaccourci?: boolean;
}

export function Parametres({
  open,
  onOpenChange,
  projet,
  onChange,
  onOuvrirSupport,
  retourFocus,
  rubrique: demandee = null,
  cible = null,
  parRaccourci = false,
}: Props) {
  // Choix de l'utilisateur (retenu) et lien direct en cours, gardés à part : un lien direct ne
  // remplace pas le choix, et la roue rouvre la rubrique retenue après sa fermeture.
  const [choisie, setChoisie] = useState<string | null>(lireRubriqueRetenue);
  const [lien, setLien] = useState(demandee);
  const [vueDemandee, setVueDemandee] = useState(demandee);
  const [recherche, setRecherche] = useState("");
  const [focusRail, setFocusRail] = useState<string | null>(null);
  const [rubriqueEtroite, setRubriqueEtroite] = useState<string | null>(demandee);
  const [largeur, setLargeur] = useState(() =>
    typeof window === "undefined" ? 960 : window.innerWidth,
  );
  const [, setVersionGarde] = useState(0);
  const [garde] = useState(() => creerGardeBrouillons(() => setVersionGarde((v) => v + 1)));
  const [enregistrementBoite, setEnregistrementBoite] = useState(false);

  const titreRubrique = useRef<HTMLHeadingElement>(null);
  const avantOuverture = useRef<HTMLElement | null>(null);
  const boutonsRail = useRef<Record<string, HTMLButtonElement | null>>({});

  if (demandee !== vueDemandee) {
    setVueDemandee(demandee);
    setLien(demandee);
    setRubriqueEtroite(demandee);
  }

  useEffect(() => {
    if (!open) return;
    const maj = () => setLargeur(window.innerWidth);
    maj();
    window.addEventListener("resize", maj);
    return () => window.removeEventListener("resize", maj);
  }, [open]);

  const aBrouillon = open && garde.aSaisieNonEnregistree();
  useEffect(() => {
    if (!aBrouillon) return;
    function surFermeture(event: BeforeUnloadEvent) {
      gererFermetureNavigateur(true, event);
    }
    window.addEventListener("beforeunload", surFermeture);
    return () => window.removeEventListener("beforeunload", surFermeture);
  }, [aBrouillon]);

  const disponibles = rubriquesDisponibles(RUBRIQUES, projet !== null);
  const courante = rubriqueInitiale(disponibles, rubriqueOuverte(lien, choisie));
  const Contenu = courante?.contenu;
  // `rail.ts` (spec 48) nomme la rubrique `usage-et-cout`, tandis que `IDS_RUBRIQUES` (spec 33)
  // porte `usage` : le seul remappage est ici, vers l'id du rail ; la rubrique d'origine revient
  // ensuite telle quelle (son id reste `usage` partout ailleurs).
  const sections = sectionsDuRail(
    RUBRIQUES.map((origine) => ({
      id: origine.id === "usage" ? "usage-et-cout" : origine.id,
      libelle: origine.libelle,
      motsCles: origine.motsCles,
      origine,
    })),
    { avecProjet: projet !== null, recherche },
  ).map((section) => ({ ...section, rubriques: section.rubriques.map((r) => r.origine) }));
  const idsVisibles = sections.flatMap((s) => s.rubriques.map((r) => r.id));
  const vue = vueFenetreParametres(largeur, rubriqueEtroite);
  const boite = garde.boiteOuverte();

  function activerRubrique(id: string) {
    // Recliquer la rubrique affichée par un lien garde sa cible : la perdre remonterait la rubrique,
    // sans sa saisie en cours.
    setLien((l) => (l === id && vue.afficherContenu ? l : null));
    setChoisie(id);
    setFocusRail(id);
    setRubriqueEtroite(id);
    retenirRubrique(id);
  }

  function demanderRubrique(id: string) {
    const idCourante = courante?.id ?? "";
    garde.demanderSortie(idCourante, { type: "rubrique", cible: id }, () => activerRubrique(id));
  }

  function demanderFermeture(suivant: boolean) {
    if (suivant) {
      onOpenChange(true);
      return;
    }
    const idCourante = courante?.id ?? "";
    garde.demanderSortie(idCourante, { type: "fermer" }, () => {
      setRubriqueEtroite(null);
      setRecherche("");
      onOpenChange(false);
    });
  }

  function demanderRetourListe() {
    const idCourante = courante?.id ?? "";
    garde.demanderSortie(idCourante, { type: "rubrique", cible: "__liste__" }, () => {
      setRubriqueEtroite(null);
    });
  }

  async function confirmerEnregistrerBoite() {
    setEnregistrementBoite(true);
    try {
      await garde.enregistrer();
    } finally {
      setEnregistrementBoite(false);
    }
  }

  return (
    <>
      <Dialog open={open} onOpenChange={demanderFermeture}>
        <DialogContent
          sansAnimation={parRaccourci}
          showCloseButton={false}
          aria-describedby={undefined}
          onOpenAutoFocus={() => {
            const actif = document.activeElement;
            avantOuverture.current =
              actif instanceof HTMLElement && actif !== document.body ? actif : null;
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            const avant = avantOuverture.current;
            const utilisable = avant?.isConnected && !avant.matches(":disabled");
            // Barre masquée (fenêtre étroite) : pas de roue, la saisie du message reprend le focus.
            const cible = utilisable
              ? avant
              : (retourFocus.current ??
                document.querySelector<HTMLElement>('textarea[aria-label="Message"]'));
            cible?.focus();
          }}
          className="flex h-160 max-h-[calc(100dvh-2rem)] flex-col gap-0 overflow-hidden p-0 sm:max-w-240"
        >
          <header className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline py-2 pr-2 pl-4 sm:pl-5">
            <div className="flex min-w-0 items-center gap-2">
              {vue.afficherRetour ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={demanderRetourListe}
                  aria-label="Retour à la liste des rubriques"
                >
                  <ArrowLeft aria-hidden />
                  Rubriques
                </Button>
              ) : null}
              <DialogTitle className="truncate text-body-md-strong text-ink">
                Paramètres
              </DialogTitle>
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={() => demanderFermeture(false)}
            >
              <X aria-hidden />
              <span className="sr-only">Fermer</span>
            </Button>
          </header>

          {courante && Contenu ? (
            <ContexteGardeBrouillons value={garde}>
              <div className="flex min-h-0 flex-1">
                {vue.afficherRail ? (
                  <nav
                    aria-label="Rubriques des paramètres"
                    className={classes(
                      "overflow-y-auto bg-canvas-soft p-3",
                      vue.mode === "liste"
                        ? "w-full flex-1"
                        : "w-56 shrink-0 border-r border-hairline",
                    )}
                  >
                    <Input
                      type="search"
                      aria-label="Rechercher une rubrique"
                      placeholder="Rechercher"
                      value={recherche}
                      onChange={(event) => setRecherche(event.target.value)}
                      onKeyDown={(event) => {
                        const premier = entreeRechercheRail(idsVisibles, event.key);
                        if (premier) {
                          event.preventDefault();
                          demanderRubrique(premier);
                        }
                      }}
                      className="mb-3"
                    />
                    {projet ? null : (
                      <p className="px-2 pb-3 text-body-sm text-mute">Ouvre un projet</p>
                    )}
                    {sections.length === 0 ? (
                      <p className="px-2 text-body-sm text-mute">Aucune rubrique</p>
                    ) : null}
                    {sections.map(({ groupe, intertitre, rubriques }) => (
                      <div key={intertitre} className="grid gap-1 pb-3">
                        <p className="px-2 pt-1 text-caption text-mute">
                          {intertitre}
                          {intertitre === "Données du projet" && groupe === "Projet" && projet ? (
                            <span className="block truncate text-body-sm-strong text-ink">
                              {projet.nom}
                            </span>
                          ) : null}
                        </p>
                        <ul className="grid gap-0.5">
                          {rubriques.map((rubrique) => {
                            const Icone = rubrique.icone;
                            const active = rubrique.id === courante.id;
                            const modifiee = garde.aPointDansLeRail(rubrique.id);
                            return (
                              <li key={rubrique.id}>
                                <button
                                  ref={(el) => {
                                    boutonsRail.current[rubrique.id] = el;
                                  }}
                                  type="button"
                                  tabIndex={tabIndexRail(
                                    rubrique.id,
                                    focusRail ?? courante.id,
                                    idsVisibles,
                                  )}
                                  aria-current={active ? "page" : undefined}
                                  onFocus={() => setFocusRail(rubrique.id)}
                                  onClick={() => demanderRubrique(rubrique.id)}
                                  onKeyDown={(event) => {
                                    if (
                                      event.key !== "ArrowDown" &&
                                      event.key !== "ArrowUp" &&
                                      event.key !== "Enter"
                                    ) {
                                      return;
                                    }
                                    event.preventDefault();
                                    const action = actionClavierRail(
                                      idsVisibles,
                                      rubrique.id,
                                      event.key,
                                    );
                                    if (action.focus) {
                                      setFocusRail(action.focus);
                                      boutonsRail.current[action.focus]?.focus();
                                    }
                                    if (action.ouvrir) {
                                      demanderRubrique(action.ouvrir);
                                    }
                                  }}
                                  className={classes(
                                    "flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-body-sm transition-appui hover:bg-canvas-soft-2 motion-reduce:transition-none",
                                    focusRing,
                                    active && "bg-canvas-soft-2 text-ink",
                                  )}
                                >
                                  <Icone aria-hidden className="size-4 shrink-0 text-mute" />
                                  <span className="min-w-0 flex-1 truncate">
                                    {rubrique.libelle}
                                  </span>
                                  {modifiee ? (
                                    <>
                                      <span
                                        aria-hidden
                                        className="size-2 shrink-0 rounded-full bg-warning"
                                      />
                                      <span className="sr-only">
                                        (modifications non enregistrées)
                                      </span>
                                    </>
                                  ) : null}
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    ))}
                  </nav>
                ) : null}

                {vue.afficherContenu ? (
                  <section
                    // Une section par rubrique : chacune s'ouvre en haut.
                    key={courante.id}
                    aria-labelledby="titre-rubrique"
                    className="min-w-0 flex-1 overflow-x-hidden overflow-y-auto p-4 sm:p-6"
                  >
                    <h2
                      ref={titreRubrique}
                      id="titre-rubrique"
                      // Reprend le focus après une suppression confirmée (spec 22).
                      tabIndex={-1}
                      className={classes("mb-4 rounded-sm text-body-md-strong text-ink", focusRing)}
                    >
                      {courante.libelle}
                    </h2>
                    <div className="grid gap-3">
                      <RetourSuppression value={titreRubrique}>
                        <Contenu
                          projet={projet}
                          onChange={onChange}
                          // La cible de Fournisseurs ou de Données suit le lien direct : quitter la
                          // rubrique l'oublie (spec 73 : la boîte d'ajout ne se rouvre pas).
                          // Le passage d'un document (spec 51) reste visé.
                          cible={lien !== null || estCibleDocument(cible) ? cible : null}
                          onOuvrirRubrique={demanderRubrique}
                          onOuvrirSupport={
                            onOuvrirSupport
                              ? (fiche) => {
                                  onOuvrirSupport(fiche);
                                  setRecherche("");
                                  onOpenChange(false);
                                }
                              : undefined
                          }
                        />
                      </RetourSuppression>
                    </div>
                  </section>
                ) : null}
              </div>
            </ContexteGardeBrouillons>
          ) : null}
        </DialogContent>
      </Dialog>

      <AlertDialog
        open={boite !== null}
        onOpenChange={(ouverte) => {
          if (!ouverte && !enregistrementBoite) garde.annuler();
        }}
      >
        <AlertDialogContent
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            // « Abandonner » a pu ouvrir un formulaire, qui a déjà pris le focus : il le garde.
            const section = titreRubrique.current?.closest("section");
            if (section?.contains(document.activeElement)) return;
            // Sans défiler : un enregistrement refusé vient de montrer pourquoi, plus bas.
            titreRubrique.current?.focus({ preventScroll: true });
          }}
        >
          <AlertDialogHeader>
            <AlertDialogTitle>Modifications non enregistrées</AlertDialogTitle>
            <AlertDialogDescription>
              Tu as des modifications en cours. Veux-tu les enregistrer avant de continuer ?
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={enregistrementBoite} onClick={() => garde.annuler()}>
              Annuler
            </AlertDialogCancel>
            <Button
              type="button"
              variant="ghost"
              disabled={enregistrementBoite}
              onClick={() => garde.abandonner()}
            >
              Abandonner
            </Button>
            <AlertDialogAction
              disabled={enregistrementBoite}
              onClick={(event) => {
                event.preventDefault();
                void confirmerEnregistrerBoite();
              }}
            >
              Enregistrer
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
