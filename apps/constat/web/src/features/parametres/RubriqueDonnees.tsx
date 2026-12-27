import { useContext, useState } from "react";
import { ArrowLeft, Download, Sparkles } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import {
  confirmerContrat,
  definirContrat,
  definirPolarite,
  definirRelations,
  exporterContrat,
  lancerAssistant,
  ouvrirProjet,
  type Additivite,
  type Agregation,
  type ColonneContrat,
  type ColonneProfil,
  type Contrat,
  type Polarite,
  type ProjetOuvert,
  type Relation,
  type RoleColonne,
} from "@/lib/projets";
import { useRaisonAssistant } from "@/features/modeleDefaut/useRaisonAssistant";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import { CalendrierProjet, DeclarationCalendrier, useCalendrierProjet } from "./CalendrierProjet";
import { ContexteGardeBrouillons, useDeclarerBrouillon } from "./ContexteBrouillons";
import {
  DECLARATION_SOURCE,
  fusionnerDeclarations,
  type DeclarationBrouillon,
} from "./gardeBrouillons";
import {
  champsAConfirmer,
  enregistrable,
  erreurAdditivite,
  uniciteDeLaCle,
} from "./contratEnrichi";
import { champsModifies, libelleCompletude, memeRelation, relationsDeTable } from "./donnees";
import { RelationsEcartees } from "./RelationsEcartees";
import {
  creerBrouillonSource,
  enregistrerBrouillonSource,
  estModifieSource,
  filtrerColonnes,
  modifierPolariteBrouillon,
  pastillesColonne,
  polaritesModifiees,
  type BrouillonSource,
  type FiltreColonnes,
  type PastilleColonne,
} from "./donneesMaitreDetail";
import { PastilleAConfirmer } from "./PastilleAConfirmer";
import { ImportContrat, type RelectureImport } from "./ImportContrat";
import { RelectureChamps } from "./RelectureChamps";
import { VoletApercu } from "./VoletApercu";
import { VoletDepots } from "./VoletDepots";
import { VoletQualite } from "./VoletQualite";
import { VoletRemarques } from "./VoletRemarques";
import {
  appliquerSelection,
  avecChoix,
  champsARelire,
  type ChoixRelecture,
  type PropositionDocumentation,
} from "./relecture";
import { libelleTypeSemantique } from "./remarques";

const ROLES: RoleColonne[] = ["mesure", "dimension", "date", "identifiant", "autre"];
const AGREGATIONS: Agregation[] = ["somme", "moyenne", "aucune"];
const MAX_CLE = 3;
const ADDITIVITES: { valeur: Additivite; libelle: string }[] = [
  { valeur: "additive", libelle: "additive" },
  { valeur: "semi_additive", libelle: "semi-additive" },
  { valeur: "non_additive", libelle: "non additive" },
];
const POLARITES: { valeur: Polarite; libelle: string }[] = [
  { valeur: "HIGHER_IS_BETTER", libelle: "hausse bonne" },
  { valeur: "LOWER_IS_BETTER", libelle: "hausse mauvaise" },
  { valeur: "TARGET_BASED", libelle: "cible" },
  { valeur: "NEUTRAL_CATEGORICAL", libelle: "neutre" },
];

const FILTRES: { valeur: FiltreColonnes; libelle: string }[] = [
  { valeur: "tout", libelle: "Tout" },
  { valeur: "a_confirmer", libelle: "À confirmer" },
  { valeur: "a_documenter", libelle: "À documenter" },
  { valeur: "sensibles", libelle: "Sensibles" },
];

const STYLE_PASTILLE: Record<PastilleColonne, { libelle: string; classe: string }> = {
  a_confirmer: { libelle: "à confirmer", classe: "bg-canvas-soft-2 text-ink" },
  sensible: { libelle: "sensible", classe: "bg-warning-soft text-warning-deep" },
  a_documenter: { libelle: "à documenter", classe: "bg-canvas-soft-2 text-body" },
  alerte: { libelle: "alerte", classe: "bg-error-soft text-error-deep" },
};

const ENTETE: {
  champ: keyof Pick<
    Contrat,
    "titre" | "description" | "grain" | "proprietaire" | "origine" | "fraicheur"
  >;
  libelle: string;
  max?: number;
  long?: boolean;
}[] = [
  { champ: "titre", libelle: "Titre" },
  { champ: "grain", libelle: "Grain (une ligne =)", max: 200 },
  { champ: "description", libelle: "Description", max: 500, long: true },
  { champ: "proprietaire", libelle: "Propriétaire" },
  { champ: "origine", libelle: "Origine" },
  { champ: "fraicheur", libelle: "Fraîcheur" },
];

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
  /** Source à montrer à l'ouverture (palette) ; sinon la première. */
  source?: string | null;
}

/** Rubrique « Données » en maître-détail (spec 48) : sources et colonnes à gauche, fiche à droite. */
export function RubriqueDonnees({ projet, onChange, source = null }: Props) {
  const tables = projet.sources.map((s) => s.table);
  const [choisie, setChoisie] = useState<string | null>(source);
  const garde = useContext(ContexteGardeBrouillons);
  const calendrier = useCalendrierProjet(projet, onChange);

  if (tables.length === 0) {
    return (
      <div className="grid gap-4">
        <DeclarationCalendrier etat={calendrier} />
        <CalendrierProjet etat={calendrier} />
        <div className="grid justify-items-start gap-2 rounded-md border border-hairline bg-canvas-soft p-3">
          <p className="text-body-sm text-mute">
            Aucune source. Ajoute un fichier depuis la barre de côté : son contrat est prérempli au
            dépôt.
          </p>
        </div>
      </div>
    );
  }

  const table = choisie && tables.includes(choisie) ? choisie : (tables[0] ?? "");

  function demanderSource(suivante: string) {
    if (suivante === table) return;
    if (garde) {
      // Seule la fiche de la source compte ici : le calendrier ne change pas avec la source.
      garde.demanderSortie(
        DECLARATION_SOURCE,
        { type: "rubrique", cible: `source:${suivante}` },
        () => setChoisie(suivante),
      );
    } else {
      setChoisie(suivante);
    }
  }

  return (
    <div className="grid gap-4">
      <CalendrierProjet etat={calendrier} />
      <SourceMaitreDetail
        key={`${projet.id}:${table}`}
        projet={projet}
        table={table}
        tables={tables}
        onChoisirTable={demanderSource}
        onChange={onChange}
        declarationCalendrier={calendrier.declaration}
      />
    </div>
  );
}

function SourceMaitreDetail({
  projet,
  table,
  tables,
  onChoisirTable,
  onChange,
  declarationCalendrier,
}: {
  projet: ProjetOuvert;
  table: string;
  tables: string[];
  onChoisirTable: (table: string) => void;
  onChange: () => Promise<void>;
  declarationCalendrier: DeclarationBrouillon;
}) {
  const ouvert = projet.contrats[table];
  const profil = projet.sources.find((s) => s.table === table);

  const [initial, setInitial] = useState<BrouillonSource | null>(() =>
    ouvert && profil ? creerBrouillonSource(ouvert.contrat, profil) : null,
  );
  const [brouillon, setBrouillon] = useState<BrouillonSource | null>(() =>
    ouvert && profil ? creerBrouillonSource(ouvert.contrat, profil) : null,
  );
  const [precedentContrat, setPrecedentContrat] = useState(ouvert?.contrat ?? null);
  const [precedentProfil, setPrecedentProfil] = useState(profil ?? null);
  const [colonneChoisie, setColonneChoisie] = useState<string | null>(null);
  const [filtre, setFiltre] = useState<FiltreColonnes>("tout");
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enregistre, setEnregistre] = useState(false);
  const [yaml, setYaml] = useState<string | null>(null);
  const [relecture, setRelecture] = useState<{
    proposition: PropositionDocumentation;
    rejets: string[];
    choix: ChoixRelecture;
  } | null>(null);
  const [relectureImport, setRelectureImport] = useState<RelectureImport | null>(null);
  // Spec 94 : sans modèle par défaut prêt, l'assistant ne part pas ; la saisie à la main reste.
  const raisonAssistant = useRaisonAssistant("documenter", projet.id);

  // Si le contrat ou le profil change côté serveur (nouveau dépôt, enregistrement, confirmation),
  // on met à jour l'état initial ; le brouillon suit s'il était intact.
  if (ouvert && profil && (ouvert.contrat !== precedentContrat || profil !== precedentProfil)) {
    const intact = !initial || !brouillon || !estModifieSource(initial, brouillon);
    const frais = creerBrouillonSource(ouvert.contrat, profil);
    setPrecedentContrat(ouvert.contrat);
    setPrecedentProfil(profil);
    setInitial(frais);
    if (intact) setBrouillon(creerBrouillonSource(ouvert.contrat, profil));
    // Le YAML exporté date d'avant : « Télécharger » donnerait un contrat périmé.
    setYaml(null);
  }

  const modifie = initial !== null && brouillon !== null && estModifieSource(initial, brouillon);
  // Comme l'import (`raisonImportBloque`) : appliquer une sélection enverrait aussi la saisie.
  const raisonDocumenter =
    raisonAssistant ??
    (modifie
      ? "La fiche a des modifications non enregistrées. Enregistre-les ou abandonne-les avant de demander une proposition : elle s'applique au contrat enregistré."
      : null);

  async function enregistrer(): Promise<boolean> {
    if (!initial || !brouillon || !ouvert) return true;
    if (!enregistrable(brouillon.contrat)) {
      setErreur("Corrige l'additivité avant d'enregistrer.");
      return false;
    }
    const brouillonComplet: BrouillonSource = {
      ...brouillon,
      contrat: { ...brouillon.contrat, tests: ouvert.contrat.tests },
    };
    setOccupe(true);
    setErreur(null);
    try {
      await enregistrerBrouillonSource(initial, brouillonComplet, {
        definirContrat: (c) => definirContrat(projet.id, table, c),
        definirPolarite: (col, pol) => definirPolarite(projet.id, table, col, pol),
      });
      // Met à jour l'initial tout de suite pour que le relâchement de la garde soit immédiat.
      setInitial(structuredClone(brouillonComplet));
      await onChange();
      setEnregistre(true);
      return true;
    } catch (e) {
      setErreur(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  // La garde ne connaît qu'une déclaration par rubrique : celle de la source et celle du
  // calendrier (spec 50) sont fusionnées ici.
  const declarationSource: DeclarationBrouillon = {
    modifie,
    enregistrer,
    abandonner: () => {
      if (initial) setBrouillon(structuredClone(initial));
      setErreur(null);
    },
  };
  useDeclarerBrouillon("donnees", fusionnerDeclarations(declarationSource, declarationCalendrier));
  // La fiche seule, pour le changement de source (le calendrier n'est pas concerné).
  useDeclarerBrouillon(DECLARATION_SOURCE, declarationSource);

  if (!ouvert || !profil || !initial || !brouillon) return null;

  const contrat = brouillon.contrat;
  const nbChampsModifies =
    champsModifies(initial.contrat, contrat).length + polaritesModifiees(initial, brouillon).length;
  const sensibles = contrat.colonnes.filter((c) => c.sensible).length;
  const cle = contrat.cle ?? [];
  const unicite = uniciteDeLaCle(cle, ouvert.contrat.cle ?? [], profil.cle_unique);
  const aConfirmer = new Set(champsAConfirmer(ouvert.contrat));

  const colonnesFiltrees = filtrerColonnes(contrat.colonnes, profil.colonnes, filtre);
  const colonneActive =
    colonneChoisie === null
      ? null
      : (contrat.colonnes.find((c) => c.nom === colonneChoisie) ?? null);
  const faitsActifs =
    colonneActive === null ? undefined : profil.colonnes.find((c) => c.nom === colonneActive.nom);

  function changerEntete(champ: (typeof ENTETE)[number]["champ"], valeur: string) {
    setBrouillon((b) => (b ? { ...b, contrat: { ...b.contrat, [champ]: valeur } } : b));
    setEnregistre(false);
  }

  function changerCle(nom: string) {
    setBrouillon((b) => {
      if (!b) return b;
      const actuelle = b.contrat.cle ?? [];
      const suivante = actuelle.includes(nom)
        ? actuelle.filter((n) => n !== nom)
        : [...actuelle, nom];
      return { ...b, contrat: { ...b.contrat, cle: suivante } };
    });
    setEnregistre(false);
  }

  function changerColonne(nom: string, modif: Partial<ColonneContrat>) {
    setBrouillon((b) =>
      b
        ? {
            ...b,
            contrat: {
              ...b.contrat,
              colonnes: b.contrat.colonnes.map((c) => (c.nom === nom ? { ...c, ...modif } : c)),
            },
          }
        : b,
    );
    setEnregistre(false);
  }

  function changerPolarite(nom: string, polarite: Polarite) {
    setBrouillon((b) => (b ? modifierPolariteBrouillon(b, nom, polarite) : b));
    setEnregistre(false);
  }

  async function agir(action: () => Promise<unknown>): Promise<boolean> {
    setOccupe(true);
    setErreur(null);
    try {
      await action();
      await onChange();
      return true;
    } catch (e) {
      setErreur(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  // Recalculés sur le contrat enregistré : il a pu changer depuis la proposition.
  const champsRelus = relecture
    ? avecChoix(champsARelire(ouvert.contrat, relecture.proposition), relecture.choix)
    : [];

  async function proposerDocumentation() {
    setOccupe(true);
    setErreur(null);
    try {
      const sortie = await lancerAssistant<PropositionDocumentation>(
        "documenter",
        projet.id,
        table,
      );
      if (sortie.etat === "propose" && sortie.proposition) {
        setRelecture({ proposition: sortie.proposition, rejets: sortie.rejets, choix: {} });
      } else if (sortie.etat === "refuse") {
        setRelecture(null);
        setErreur(sortie.rejets[0] ?? "L'assistant a refusé la demande.");
      } else {
        setRelecture(null);
        setErreur("L'assistant n'a pas rendu de proposition lisible. Rien n'a changé.");
      }
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  async function appliquerRelecture() {
    if (!relecture) return;
    const suivant = { ...appliquerSelection(contrat, champsRelus), tests: ouvert?.contrat.tests };
    if (await agir(() => definirContrat(projet.id, table, suivant))) {
      setRelecture(null);
      setEnregistre(true);
    }
  }

  async function exporter() {
    setErreur(null);
    try {
      setYaml(await exporterContrat(projet.id, table));
    } catch (e) {
      setErreur(messageErreur(e));
    }
  }

  const proposees = relationsDeTable(projet.relations, table, "proposee");
  const confirmees = relationsDeTable(projet.relations, table, "confirmee");

  const ecartees = relationsDeTable(projet.relations, table, "ecartee");

  function changerStatutRelation(relation: Relation, statut: Relation["statut"] | null) {
    void agir(async () => {
      // Relues : un dépôt a pu en proposer d'autres depuis l'affichage.
      const { relations } = await ouvrirProjet(projet.id);
      const autres = relations.filter((r) => !memeRelation(r, relation));
      await definirRelations(projet.id, statut ? [...autres, { ...relation, statut }] : autres);
    });
  }

  return (
    <div className="flex min-w-0 flex-col gap-4 md:flex-row md:items-start">
      {/* Volet maître : sources puis colonnes avec filtre et pastilles */}
      <aside
        aria-label="Sources et colonnes"
        className="grid w-full shrink-0 gap-3 rounded-md border border-hairline bg-canvas-soft p-3 md:w-56"
      >
        <div className="grid gap-1">
          <p className="text-caption text-mute">Sources</p>
          <ul aria-label="Sources du projet" className="grid gap-0.5">
            {tables.map((nom) => {
              const active = nom === table;
              const info = projet.sources.find((s) => s.table === nom);
              return (
                <li key={nom}>
                  <button
                    type="button"
                    aria-current={active ? "true" : undefined}
                    onClick={() => {
                      if (active) setColonneChoisie(null);
                      else onChoisirTable(nom);
                    }}
                    className={classes(
                      "flex w-full items-baseline justify-between gap-2 rounded-sm px-2 py-1 text-left text-body-sm transition-appui hover:bg-canvas-soft-2 motion-reduce:transition-none",
                      focusRing,
                      active && colonneChoisie === null && "bg-canvas-soft-2 text-ink",
                      active && colonneChoisie !== null && "text-ink",
                    )}
                  >
                    <span className="min-w-0 truncate">{nom}</span>
                    {info ? (
                      <span className="shrink-0 text-caption text-mute">{info.lignes}</span>
                    ) : null}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>

        <div className="grid gap-2 border-t border-hairline pt-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-caption text-mute">
              Colonnes ({colonnesFiltrees.length}/{contrat.colonnes.length})
            </span>
            {colonneChoisie !== null ? (
              <button
                type="button"
                onClick={() => setColonneChoisie(null)}
                className={classes("rounded-sm text-caption text-link hover:underline", focusRing)}
              >
                Source
              </button>
            ) : null}
          </div>

          <div role="group" aria-label="Filtrer les colonnes" className="flex flex-wrap gap-1">
            {FILTRES.map((f) => {
              const actif = filtre === f.valeur;
              return (
                <button
                  key={f.valeur}
                  type="button"
                  aria-pressed={actif}
                  onClick={() => setFiltre(f.valeur)}
                  className={classes(
                    "rounded-sm border px-1.5 py-0.5 text-caption transition-appui motion-reduce:transition-none",
                    focusRing,
                    actif
                      ? "border-primary bg-primary text-on-primary"
                      : "border-hairline bg-canvas text-body hover:bg-canvas-soft-2",
                  )}
                >
                  {f.libelle}
                </button>
              );
            })}
          </div>

          {colonnesFiltrees.length === 0 ? (
            <div className="grid justify-items-start gap-1.5 py-1">
              <p className="text-caption text-mute">Aucune colonne pour ce filtre.</p>
              <Button type="button" variant="ghost" size="sm" onClick={() => setFiltre("tout")}>
                Tout afficher
              </Button>
            </div>
          ) : (
            <ul aria-label={`Colonnes de ${table}`} className="grid max-h-80 gap-1 overflow-y-auto">
              {colonnesFiltrees.map((colonne) => {
                const profilCol = profil.colonnes.find((c) => c.nom === colonne.nom);
                const pastilles = pastillesColonne(colonne, profilCol);
                const active = colonneChoisie === colonne.nom;
                return (
                  <li key={colonne.nom}>
                    <button
                      type="button"
                      aria-current={active ? "true" : undefined}
                      onClick={() => setColonneChoisie(colonne.nom)}
                      className={classes(
                        "grid w-full gap-1 rounded-sm px-2 py-1.5 text-left transition-appui hover:bg-canvas-soft-2 motion-reduce:transition-none",
                        focusRing,
                        active && "bg-canvas-soft-2",
                      )}
                    >
                      <span className="flex items-baseline justify-between gap-2">
                        <span className="min-w-0 truncate text-body-sm text-ink">
                          {colonne.nom}
                        </span>
                        {profilCol ? (
                          <span className="shrink-0 font-mono text-caption-mono text-mute">
                            {profilCol.type}
                          </span>
                        ) : null}
                      </span>
                      {pastilles.length > 0 ? (
                        <span className="flex flex-wrap gap-1">
                          {pastilles.map((p) => (
                            <span
                              key={p}
                              className={classes(
                                "rounded-sm px-1 py-0.5 text-caption",
                                STYLE_PASTILLE[p].classe,
                              )}
                            >
                              {STYLE_PASTILLE[p].libelle}
                            </span>
                          ))}
                        </span>
                      ) : null}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </aside>

      {/* Volet détail : barre d'enregistrement unique + fiche de la colonne ou fiche de la source */}
      <div className="grid min-w-0 flex-1 gap-4">
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-hairline bg-canvas-soft p-2.5">
          <Button
            type="button"
            size="sm"
            disabled={occupe || !modifie || !enregistrable(contrat)}
            onClick={() => void enregistrer()}
          >
            Enregistrer
          </Button>
          {aConfirmer.size > 0 ? (
            <Infobulle libelle="Applique immédiatement la confirmation de toutes les propositions">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={occupe || modifie}
                onClick={() => void agir(() => confirmerContrat(projet.id, table))}
              >
                Tout confirmer (immédiat)
              </Button>
            </Infobulle>
          ) : null}
          {aConfirmer.size > 0 && modifie ? (
            <span className="text-caption text-mute">Enregistre d'abord pour confirmer.</span>
          ) : null}
          {modifie ? (
            <span className="text-caption text-mute">
              {nbChampsModifies} modification{nbChampsModifies > 1 ? "s" : ""} non enregistrée
              {nbChampsModifies > 1 ? "s" : ""}
            </span>
          ) : null}
          {enregistre && !modifie ? (
            <span role="status" className="text-caption text-mute">
              Enregistré
            </span>
          ) : null}
        </div>
        {erreur ? (
          <p role="alert" className="text-body-sm text-error-deep">
            {erreur}
          </p>
        ) : null}

        {colonneActive ? (
          <FicheColonne
            colonne={colonneActive}
            faits={faitsActifs}
            polarite={brouillon.polarites[colonneActive.nom] ?? null}
            polariteModifiee={
              (brouillon.polarites[colonneActive.nom] ?? null) !==
              (initial.polarites[colonneActive.nom] ?? null)
            }
            occupe={occupe}
            aConfirmer={aConfirmer}
            autresColonnes={contrat.colonnes
              .map((c) => c.nom)
              .filter((n) => n !== colonneActive.nom)}
            confirmable={!modifie}
            onRetourSource={() => setColonneChoisie(null)}
            onChange={(modif) => changerColonne(colonneActive.nom, modif)}
            onPolarite={(pol) => changerPolarite(colonneActive.nom, pol)}
            onConfirmer={() =>
              void agir(() => confirmerContrat(projet.id, table, [colonneActive.nom]))
            }
          />
        ) : (
          <div className="grid min-w-0 gap-4">
            <div className="flex flex-wrap items-center gap-2 text-body-sm">
              <span className="text-body-sm-strong text-ink">{table}</span>
              <span className="text-ink">Complétude : {libelleCompletude(ouvert.completude)}</span>
              <span className="text-mute">(colonnes avec libellé et description)</span>
              {sensibles > 0 ? (
                <span className="text-mute">
                  {sensibles} colonne{sensibles > 1 ? "s" : ""} sensible{sensibles > 1 ? "s" : ""}
                </span>
              ) : null}
            </div>

            <p className="rounded-sm bg-canvas-soft p-2 text-caption text-mute">
              Colonne sensible : un garde-fou, pas une garantie. Une requête qui transforme une
              valeur sensible (<code>upper(email)</code>, <code>salaire + 1</code>) masque tout son
              aperçu, parfois à tort. Restent possibles : une déduction par filtre ou par tri, et un
              arrondi sur un groupe d'une seule ligne.
            </p>

            {contrat.colonnes_retirees.length > 0 ? (
              <p
                role="status"
                className="rounded-sm bg-warning-soft p-2 text-body-sm text-warning-deep"
              >
                Colonnes retirées au dernier dépôt : {contrat.colonnes_retirees.join(", ")}.
              </p>
            ) : null}

            <div className="grid gap-3 sm:grid-cols-2">
              {ENTETE.map(({ champ, libelle, max, long }) => (
                <label key={champ} className={long ? "grid gap-1 sm:col-span-2" : "grid gap-1"}>
                  <span className="text-caption text-mute">{libelle}</span>
                  {long ? (
                    <Textarea
                      value={contrat[champ]}
                      maxLength={max}
                      onChange={(event) => changerEntete(champ, event.target.value)}
                      className="min-h-16 text-body-sm"
                    />
                  ) : (
                    <Input
                      value={contrat[champ]}
                      maxLength={max}
                      onChange={(event) => changerEntete(champ, event.target.value)}
                    />
                  )}
                </label>
              ))}
            </div>

            <fieldset className="grid gap-2 rounded-sm border border-hairline p-3">
              <legend className="px-1 text-body-sm-strong text-ink">Clé de la source</legend>
              <p className="flex flex-wrap items-center gap-2 text-body-sm text-mute">
                <span>Les colonnes dont la combinaison identifie une ligne (3 au plus).</span>
                {cle.length === 0 ? <span>Aucune clé.</span> : null}
                {unicite === "unique" ? (
                  <span className="text-ink">Unique dans le dernier dépôt.</span>
                ) : null}
                {unicite === "non_unique" ? (
                  <span role="status" className="text-warning-deep">
                    Non unique dans le dernier dépôt.
                  </span>
                ) : null}
                {unicite === "a_verifier" ? (
                  <span>Unicité vérifiée à l'enregistrement.</span>
                ) : null}
                {aConfirmer.has("cle") ? <PastilleAConfirmer champ="Clé de la source" /> : null}
              </p>
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                {contrat.colonnes.map((c) => {
                  const dans = cle.includes(c.nom);
                  return (
                    <label key={c.nom} className="flex items-center gap-1.5 text-body-sm text-ink">
                      <input
                        type="checkbox"
                        checked={dans}
                        disabled={!dans && cle.length >= MAX_CLE}
                        onChange={() => changerCle(c.nom)}
                        className="size-4 accent-primary"
                      />
                      {c.nom}
                      {dans ? (
                        <span className="text-caption text-mute">({cle.indexOf(c.nom) + 1})</span>
                      ) : null}
                    </label>
                  );
                })}
              </div>
            </fieldset>

            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={occupe || raisonDocumenter !== null}
                aria-describedby={raisonDocumenter ? "raison-documenter" : undefined}
                onClick={() => void proposerDocumentation()}
              >
                <Sparkles aria-hidden />
                Proposer une documentation
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={occupe}
                onClick={() => void exporter()}
              >
                Exporter en ODCS
              </Button>
              {raisonDocumenter ? (
                <p id="raison-documenter" className="text-caption text-mute">
                  {raisonDocumenter}
                </p>
              ) : null}
            </div>

            {relecture ? (
              <RelectureChamps
                champs={champsRelus}
                rejets={relecture.rejets}
                occupe={occupe}
                bloque={modifie}
                onBasculer={({ chemin, actuel }, coche) =>
                  setRelecture(
                    (r) => r && { ...r, choix: { ...r.choix, [chemin]: { actuel, coche } } },
                  )
                }
                onAppliquer={() => void appliquerRelecture()}
                onAnnuler={() => setRelecture(null)}
              />
            ) : null}

            {yaml !== null ? (
              <div className="grid gap-2">
                <Textarea
                  readOnly
                  value={yaml}
                  aria-label={`Contrat ODCS de ${table}`}
                  className="min-h-48 font-mono text-caption"
                />
                <div>
                  <Button type="button" variant="outline" size="sm" asChild>
                    <a
                      href={`data:text/yaml;charset=utf-8,${encodeURIComponent(yaml)}`}
                      download={`${table}.contrat.yaml`}
                    >
                      <Download aria-hidden />
                      Télécharger
                    </a>
                  </Button>
                </div>
              </div>
            ) : null}

            <ImportContrat
              projet={projet.id}
              table={table}
              contrat={ouvert.contrat}
              termes={projet.termes}
              brouillonModifie={modifie}
              occupe={occupe}
              relecture={relectureImport}
              setRelecture={setRelectureImport}
              onApplique={onChange}
              onAbandonner={declarationSource.abandonner}
            />

            <VoletApercu projet={projet.id} table={table} />

            <section aria-labelledby="titre-relations" className="grid gap-2">
              <h3 id="titre-relations" className="text-body-sm-strong text-ink">
                Relations
              </h3>
              {proposees.length === 0 && confirmees.length === 0 ? (
                <p className="text-body-sm text-mute">
                  Aucune relation pour cette source. Elles sont proposées au dépôt de plusieurs
                  fichiers.
                </p>
              ) : null}
              {proposees.length > 0 ? (
                <ul aria-label="Relations proposées" className="grid gap-1">
                  {proposees.map((r) => (
                    <li key={`${r.de}>${r.vers}`} className="flex flex-wrap items-center gap-2">
                      <span className="text-body-sm text-ink">
                        {r.de} → {r.vers} ({r.cardinalite})
                      </span>
                      <span className="text-caption text-mute">proposée</span>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        disabled={occupe}
                        onClick={() => changerStatutRelation(r, "confirmee")}
                      >
                        Confirmer
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={occupe}
                        onClick={() => changerStatutRelation(r, "ecartee")}
                      >
                        Écarter
                      </Button>
                    </li>
                  ))}
                </ul>
              ) : null}
              {confirmees.length > 0 ? (
                <ul aria-label="Relations confirmées" className="grid gap-1">
                  {confirmees.map((r) => (
                    <li key={`${r.de}>${r.vers}`} className="flex flex-wrap items-center gap-2">
                      <span className="text-body-sm text-ink">
                        {r.de} → {r.vers} ({r.cardinalite})
                      </span>
                      <span className="text-caption text-mute">confirmée</span>
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={occupe}
                        onClick={() => changerStatutRelation(r, null)}
                      >
                        Retirer
                      </Button>
                    </li>
                  ))}
                </ul>
              ) : null}
              {ecartees.length > 0 ? (
                <RelationsEcartees
                  relations={ecartees}
                  occupe={occupe}
                  onRetablir={(r) => changerStatutRelation(r, "proposee")}
                />
              ) : null}
            </section>

            <VoletRemarques profil={profil} />
            <VoletQualite
              projet={projet.id}
              table={table}
              contrat={ouvert.contrat}
              controle={projet.qualite?.[table]}
              onChange={onChange}
            />
            <VoletDepots projet={projet.id} table={table} />
          </div>
        )}
      </div>
    </div>
  );
}

function faitsDe(faits: ColonneProfil | undefined): string {
  if (!faits) return "";
  const grain = faits.grain_temps ? `, grain : ${faits.grain_temps}` : "";
  const etendue =
    faits.type === "texte"
      ? faits.exemples?.join(", ")
      : faits.min !== undefined
        ? `${faits.min} à ${faits.max}`
        : "";
  return `${faits.type}, ${faits.manquants} manquants, ${faits.distincts} distincts${grain}${etendue ? `, ${etendue}` : ""}`;
}

function FicheColonne({
  colonne,
  faits,
  polarite,
  polariteModifiee,
  occupe,
  aConfirmer,
  autresColonnes,
  confirmable,
  onRetourSource,
  onChange,
  onPolarite,
  onConfirmer,
}: {
  colonne: ColonneContrat;
  faits: ColonneProfil | undefined;
  polarite: Polarite | null;
  polariteModifiee: boolean;
  occupe: boolean;
  aConfirmer: Set<string>;
  autresColonnes: string[];
  confirmable: boolean;
  onRetourSource: () => void;
  onChange: (modif: Partial<ColonneContrat>) => void;
  onPolarite: (polarite: Polarite) => void;
  onConfirmer: () => void;
}) {
  const nom = colonne.nom;
  const erreurAdd = colonne.role === "mesure" ? erreurAdditivite(colonne) : null;
  const reste = [...aConfirmer].some((c) => c.startsWith(`colonnes.${nom}.`));
  const typeSemantique = libelleTypeSemantique(faits?.type_semantique);

  return (
    <section aria-label={`Fiche de la colonne ${nom}`} className="grid min-w-0 gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" variant="ghost" size="sm" onClick={onRetourSource}>
            <ArrowLeft aria-hidden />
            Fiche de la source
          </Button>
          <h3 className="text-body-md-strong text-ink">{nom}</h3>
          {typeSemantique ? (
            <span className="rounded-sm border border-hairline bg-canvas-soft px-1.5 py-0.5 text-caption text-body">
              <span className="sr-only">Type sémantique : </span>
              {typeSemantique}
            </span>
          ) : null}
        </div>
        {reste ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={occupe || !confirmable}
            aria-label={`Confirmer la colonne ${nom}`}
            onClick={onConfirmer}
          >
            Confirmer la colonne (immédiat)
          </Button>
        ) : null}
      </div>

      {faits ? (
        <div className="grid gap-1 rounded-sm border border-hairline bg-canvas-soft p-2.5 text-caption text-mute">
          <span className="text-body-sm-strong text-ink">Profil (lecture seule)</span>
          <p className="break-words">{faitsDe(faits)}</p>
          {(faits.alertes?.length ?? 0) > 0 ? (
            <p className="text-error-deep">Alertes : {faits.alertes?.join(", ")}</p>
          ) : null}
        </div>
      ) : null}

      <label className="grid gap-1">
        <span className="text-caption text-mute">Libellé</span>
        <Input
          aria-label={`Libellé de ${nom}`}
          value={colonne.libelle}
          maxLength={80}
          onChange={(event) => onChange({ libelle: event.target.value })}
        />
      </label>

      <label className="grid gap-1">
        <span className="text-caption text-mute">Description</span>
        <Textarea
          aria-label={`Description de ${nom}`}
          value={colonne.description}
          maxLength={500}
          onChange={(event) => onChange({ description: event.target.value })}
          className="min-h-20 text-body-sm"
        />
      </label>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="grid gap-1">
          <span className="flex flex-wrap items-center gap-1.5 text-caption text-mute">
            Rôle
            {aConfirmer.has(`colonnes.${nom}.role`) ? (
              <PastilleAConfirmer champ={`Rôle de ${nom}`} />
            ) : null}
          </span>
          <Select value={colonne.role} onValueChange={(v) => onChange({ role: v as RoleColonne })}>
            <SelectTrigger size="sm" aria-label={`Rôle de ${nom}`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {ROLES.map((r) => (
                <SelectItem key={r} value={r}>
                  {r}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <label className="grid gap-1">
          <span className="text-caption text-mute">Unité</span>
          <Input
            aria-label={`Unité de ${nom}`}
            value={colonne.unite}
            maxLength={80}
            onChange={(event) => onChange({ unite: event.target.value })}
          />
        </label>

        <div className="grid gap-1">
          <span className="flex flex-wrap items-center gap-1.5 text-caption text-mute">
            Agrégation
            {aConfirmer.has(`colonnes.${nom}.agregation`) ? (
              <PastilleAConfirmer champ={`Agrégation de ${nom}`} />
            ) : null}
          </span>
          <Select
            value={colonne.agregation}
            onValueChange={(v) => onChange({ agregation: v as Agregation })}
          >
            <SelectTrigger size="sm" aria-label={`Agrégation de ${nom}`}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {AGREGATIONS.map((a) => (
                <SelectItem key={a} value={a}>
                  {a}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        {faits?.type === "nombre" ? (
          <div className="grid gap-1">
            <span className="flex flex-wrap items-center gap-1.5 text-caption text-mute">
              Polarité
              {faits.polarite_a_confirmer && !polariteModifiee ? (
                <span className="rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-ink">
                  à confirmer
                </span>
              ) : null}
            </span>
            <Select
              value={polarite ?? ""}
              disabled={occupe}
              onValueChange={(v) => onPolarite(v as Polarite)}
            >
              <SelectTrigger size="sm" aria-label={`Polarité de ${nom}`}>
                <SelectValue placeholder="non classée" />
              </SelectTrigger>
              <SelectContent>
                {POLARITES.map(({ valeur, libelle }) => (
                  <SelectItem key={valeur} value={valeur}>
                    {libelle}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        ) : null}
      </div>

      {colonne.role === "mesure" ? (
        <div className="grid gap-2 rounded-sm border border-hairline p-3">
          <span className="flex flex-wrap items-center gap-1.5 text-caption text-mute">
            Additivité
            {aConfirmer.has(`colonnes.${nom}.additivite`) ? (
              <PastilleAConfirmer champ={`Additivité de ${nom}`} />
            ) : null}
          </span>
          <div className="flex flex-wrap gap-2">
            <Select
              value={colonne.additivite ?? ""}
              onValueChange={(v) =>
                onChange({
                  additivite: v as Additivite,
                  non_additive_sur: v === "semi_additive" ? colonne.non_additive_sur : "",
                })
              }
            >
              <SelectTrigger
                size="sm"
                aria-label={`Additivité de ${nom}`}
                aria-invalid={erreurAdd !== null}
                aria-describedby={erreurAdd ? `erreur-additivite-${nom}` : undefined}
              >
                <SelectValue placeholder="Calculée à l'enregistrement" />
              </SelectTrigger>
              <SelectContent>
                {ADDITIVITES.map(({ valeur, libelle }) => (
                  <SelectItem key={valeur} value={valeur}>
                    {libelle}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>

            {colonne.additivite === "semi_additive" ? (
              <Select
                value={colonne.non_additive_sur ?? ""}
                onValueChange={(v) => onChange({ non_additive_sur: v })}
              >
                <SelectTrigger
                  size="sm"
                  aria-label={`Colonne sur laquelle ${nom} ne se somme pas`}
                  aria-invalid={erreurAdd !== null}
                  aria-describedby={erreurAdd ? `erreur-additivite-${nom}` : undefined}
                >
                  <SelectValue placeholder="ne se somme pas sur…" />
                </SelectTrigger>
                <SelectContent>
                  {autresColonnes.map((autre) => (
                    <SelectItem key={autre} value={autre}>
                      {autre}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : null}
          </div>
          {erreurAdd ? (
            <p
              id={`erreur-additivite-${nom}`}
              role="alert"
              className="text-caption text-error-deep"
            >
              {erreurAdd}
            </p>
          ) : null}
        </div>
      ) : null}

      <label className="flex flex-wrap items-center gap-2 text-body-sm text-ink">
        <input
          type="checkbox"
          aria-label={`${nom} est sensible`}
          checked={colonne.sensible}
          onChange={(event) => onChange({ sensible: event.target.checked })}
          className="size-4 accent-primary"
        />
        Colonne sensible (masquée dans les aperçus et jamais envoyée au modèle)
        {aConfirmer.has(`colonnes.${nom}.sensible`) ? (
          <PastilleAConfirmer champ={`Sensibilité de ${nom}`} />
        ) : null}
      </label>
    </section>
  );
}
