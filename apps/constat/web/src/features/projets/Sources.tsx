import { useRef, useState, type DragEvent } from "react";
import { ChevronRight, Link2, Play, TriangleAlert, Upload } from "lucide-react";
import { Infobulle } from "@/components/Infobulle";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import {
  definirEtatSource,
  definirPolarite,
  delierSource,
  deposerFeuilles,
  deposerSources,
  lierSource,
  rejouer,
  supprimerSource,
  type Automatisation,
  type CompteRenduDepot,
  type CompteRenduQualite,
  type ControleQualite,
  type FicheSupport,
  type TestContrat,
  type FeuilleClasseur,
  type OrigineSource,
  type ContratOuvert,
  type EtatLigne,
  type LiensSources,
  type Polarite,
  type Profil,
  type SourceVerifiee,
} from "@/lib/projets";
import { pluriel } from "@/lib/format";
import { cn } from "@/lib/utils";
import { classes, focusRing, lienRubrique, messageErreur } from "@/lib/ui";
import { resumeRelance } from "@/features/parametres/certifiees";
import { libelleCompletude } from "@/features/parametres/donnees";
import { LignesCompteRendu } from "@/features/parametres/LignesCompteRendu";
import { lignesCompteRendu } from "@/features/parametres/qualite";
import { LIENS_DIRECTS } from "@/features/parametres/rubriques";
import { CompteRenduRejeu, type ArretRejeu } from "@/features/support/CompteRenduRejeu";
import { propositionsPourSource, type PropositionsSource } from "@/features/support/rejeuPropose";
import { BandeauAnnuler, LienArchives, useArchivageAnnulable } from "./archivage";
import { GroupeLignes } from "./GroupeLignes";
import { LierFichier } from "./LierFichier";
import { LigneBarre } from "./LigneBarre";
import { SectionRepliable } from "./SectionRepliable";

/** Spec 70 : sous le filet, les sources suivent leur dernier dépôt. */
const activiteSource = (profil: Profil) => profil.depose_le ?? "";

interface Props {
  projet: string;
  sources: Profil[];
  contrats?: Record<string, ContratOuvert>;
  onChange: () => Promise<void>;
  /** Lien direct : ouvre les Paramètres sur une rubrique (spec 13). */
  onOuvrirParametres?: (rubrique: string) => void;
  /** Classeurs déposés sur l'accueil (spec 45) : le choix des feuilles s'ouvre dès le montage. */
  feuillesInitiales?: { fichier: File; feuilles: FeuilleClasseur[] }[];
  /** Automatisations du projet, pour proposer le rejeu sous une source redéposée (spec 47). */
  automatisations?: Automatisation[];
  /** Dernier contrôle de qualité par table, pour les tests bloquants au rejeu (spec 47). */
  qualite?: Record<string, ControleQualite>;
  /** Ouvre, ou annonce pendant une édition, le support publié par un rejeu (spec 47). */
  onOuvrirSupport?: (fiche: FicheSupport) => void;
  /** Lance l'action, après confirmation si le support ouvert a une édition à perdre. */
  avantSortieEdition?: (action: () => void) => void;
  /** Fichier du poste suivi par chaque source liée (spec 90). */
  liens?: LiensSources;
  /** Dernière vérification des sources liées (spec 90) : mises à jour et erreurs à montrer. */
  verifiees?: SourceVerifiee[];
}

/** Un classeur à plusieurs feuilles dont l'utilisateur n'a pas encore choisi les feuilles. */
interface ChoixFeuilles {
  fichier: File;
  feuilles: FeuilleClasseur[];
  choisies: string[];
}

function libelleOrigine(origine: OrigineSource): string {
  return origine.format === "xlsx"
    ? `Excel${origine.feuille ? `, feuille ${origine.feuille}` : ""}`
    : "Parquet";
}

function Etendue({ colonne }: { colonne: Profil["colonnes"][number] }) {
  if (colonne.type === "texte") return <>{colonne.exemples?.join(", ")}</>;
  if (colonne.min === undefined) return null;
  return (
    <>
      {colonne.min} à {colonne.max}
    </>
  );
}

const POLARITES: { valeur: Polarite; libelle: string }[] = [
  { valeur: "HIGHER_IS_BETTER", libelle: "hausse bonne" },
  { valeur: "LOWER_IS_BETTER", libelle: "hausse mauvaise" },
  { valeur: "TARGET_BASED", libelle: "cible" },
  { valeur: "NEUTRAL_CATEGORICAL", libelle: "neutre" },
];

type PolariteChoisie = (table: string, colonne: string, polarite: Polarite) => void;

function ChoixPolarite({
  table,
  colonne,
  occupe,
  onPolarite,
}: {
  table: string;
  colonne: Profil["colonnes"][number];
  occupe: boolean;
  onPolarite: PolariteChoisie;
}) {
  return (
    <span className="flex flex-wrap items-center gap-2">
      <Select
        // Valeur vide : le placeholder « non classée » s'affiche.
        value={colonne.polarite ?? ""}
        disabled={occupe}
        onValueChange={(valeur) => onPolarite(table, colonne.nom, valeur as Polarite)}
      >
        <SelectTrigger size="sm" aria-label={`Polarité de la colonne ${colonne.nom}`}>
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
      {colonne.polarite_a_confirmer ? (
        <span className="rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-ink">
          à confirmer
        </span>
      ) : null}
    </span>
  );
}

function ProfilDetail({
  profil,
  occupe,
  onPolarite,
}: {
  profil: Profil;
  occupe: boolean;
  onPolarite: PolariteChoisie;
}) {
  return (
    <ul aria-label={`Profil de la source ${profil.fichier}`} className="grid gap-2">
      {profil.colonnes.map((colonne) => (
        <li key={colonne.nom} className="grid gap-0.5 text-caption text-body">
          <span className="flex items-baseline justify-between gap-2">
            <span className="min-w-0 truncate font-medium text-ink">{colonne.nom}</span>
            <span className="text-mute">{colonne.type}</span>
          </span>
          <span>
            {colonne.manquants} manquants, {colonne.distincts} distincts
          </span>
          <span className="break-words">
            <Etendue colonne={colonne} />
          </span>
          {colonne.type === "nombre" ? (
            <ChoixPolarite
              table={profil.table}
              colonne={colonne}
              occupe={occupe}
              onPolarite={onPolarite}
            />
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function Source({
  profil,
  completude,
  occupe,
  onSupprimer,
  onEpingler,
  onArchiver,
  cheminLie,
  onDelier,
  onPolarite,
  onOuvrirContrat,
  propositions,
  onRejouer,
  onOuvrirAutomatisations,
}: {
  profil: Profil;
  completude?: number;
  occupe: boolean;
  onSupprimer: () => void;
  onEpingler: () => void;
  /** Archive, ou désarchive une source archivée (spec 71). */
  onArchiver: () => void;
  /** Fichier du poste que la source suit (spec 90) ; absent : source déposée. */
  cheminLie?: string;
  onDelier: () => void;
  onPolarite: PolariteChoisie;
  /** Lien direct vers la rubrique Données ; sans lui, la complétude reste dans la légende. */
  onOuvrirContrat?: () => void;
  /** Automatisations proposées au rejeu sous une source redéposée (spec 47). */
  propositions?: PropositionsSource;
  onRejouer?: (automatisationId: string) => void;
  onOuvrirAutomatisations?: () => void;
}) {
  const [ouverte, setOuverte] = useState(false);
  const idDetail = `profil-${profil.table}`;
  const lienContrat = completude !== undefined && onOuvrirContrat !== undefined;
  const dessous = (
    <div className="grid gap-1 empty:hidden">
      {lienContrat ? (
        // Hors du bouton qui déplie le profil : un bouton ne s'imbrique pas dans un autre.
        // Aligné sur le nom du fichier ; la zone de clic dépasse le texte de 4 px (cible de 24 px).
        <div className="pl-8">
          <button
            type="button"
            onClick={onOuvrirContrat}
            className={classes(
              "relative text-caption after:absolute after:-inset-x-1 after:-inset-y-1",
              lienRubrique,
            )}
          >
            Contrat {libelleCompletude(completude)}
          </button>
        </div>
      ) : null}
      {profil.avertissements && profil.avertissements.length > 0 ? (
        <ul
          aria-label={`Avertissements de la source ${profil.fichier}`}
          className="grid list-disc gap-0.5 rounded-sm bg-warning-soft p-2 pl-6 text-caption text-warning-deep"
        >
          {profil.avertissements.map((avertissement) => (
            <li key={avertissement}>{avertissement}</li>
          ))}
        </ul>
      ) : null}
      {propositions && propositions.lignes.length > 0 ? (
        <div
          role="group"
          aria-label={`Rejeux proposés pour ${profil.fichier}`}
          className="ml-6 grid gap-1 rounded-sm border border-hairline bg-canvas-soft p-2 text-caption"
        >
          <ul className="grid gap-1">
            {propositions.lignes.map((ligne) => (
              <li
                key={ligne.automatisationId}
                className="flex flex-wrap items-center justify-between gap-1.5"
              >
                <span className="min-w-0 flex-1 text-body">{ligne.texte}</span>
                {ligne.rejouable && onRejouer ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={occupe}
                    aria-label={`Rejouer ${ligne.titre}`}
                    onClick={() => onRejouer(ligne.automatisationId)}
                  >
                    <Play aria-hidden />
                    Rejouer
                  </Button>
                ) : (
                  <span className="inline-flex items-center gap-1 text-warning-deep">
                    <TriangleAlert aria-hidden className="size-3.5 shrink-0" />
                    <span>{ligne.raisonBlocage}</span>
                  </span>
                )}
              </li>
            ))}
          </ul>
          {propositions.libelleAutres ? (
            <div>
              {onOuvrirAutomatisations ? (
                <button
                  type="button"
                  onClick={onOuvrirAutomatisations}
                  className={classes("text-caption", lienRubrique)}
                >
                  {propositions.libelleAutres}
                </button>
              ) : (
                <span className="text-caption text-mute">{propositions.libelleAutres}</span>
              )}
            </div>
          ) : null}
        </div>
      ) : null}
      {ouverte ? (
        <div id={idDetail} className="grid gap-2 rounded-sm bg-canvas-soft p-2">
          {cheminLie !== undefined ? (
            <p className="text-caption text-body">
              Fichier lié : <span className="break-all text-ink">{cheminLie}</span>
            </p>
          ) : null}
          <ProfilDetail profil={profil} occupe={occupe} onPolarite={onPolarite} />
        </div>
      ) : null}
    </div>
  );
  // Spec 70 : même menu que les autres lignes, sans titre (une source garde son nom de fichier).
  // Spec 71 : Archiver ; une source archivée ne s'épingle pas.
  const archivee = profil.archive === true;
  return (
    <LigneBarre
      id={profil.table}
      libelleMenu={`Actions pour la source « ${profil.fichier} »`}
      onActiver={() => setOuverte((v) => !v)}
      attributs={{ "aria-expanded": ouverte, "aria-controls": idDetail }}
      classeBouton="gap-1 px-1"
      actions={{
        epingle: archivee ? undefined : profil.epingle === true,
        onEpingler,
        archive: archivee,
        onArchiver,
        onDelier: cheminLie !== undefined ? onDelier : undefined,
        onSupprimer,
      }}
      dessous={dessous}
    >
      <ChevronRight
        aria-hidden
        className={cn(
          "size-4 shrink-0 text-mute transition-transform duration-200 ease-out motion-reduce:transition-none",
          ouverte && "rotate-90",
        )}
      />
      <span className="grid min-w-0">
        <span className="truncate text-body-sm-strong text-ink">{profil.fichier}</span>
        <span className="text-caption text-mute">
          {pluriel(profil.lignes, "ligne")}, {pluriel(profil.colonnes.length, "colonne")}
          {completude !== undefined && !lienContrat
            ? `, contrat ${libelleCompletude(completude)}`
            : ""}
          {profil.origine ? `, ${libelleOrigine(profil.origine)}` : ""}
        </span>
      </span>
      {cheminLie !== undefined ? (
        <Infobulle libelle={`Suit ${cheminLie}`} annoncee={false}>
          <span className="ml-auto shrink-0 text-mute">
            <Link2 aria-hidden className="size-3.5" />
            <span className="sr-only">Liée à un fichier</span>
          </span>
        </Infobulle>
      ) : null}
      {profil.epingle === true ? <span className="sr-only">Épinglée</span> : null}
    </LigneBarre>
  );
}

function ligneRequetesCertifiees(requetes: CompteRenduQualite["requetes"]): string {
  if (!requetes) return "";
  const resume = resumeRelance(requetes.relancees ?? []);
  if (resume) return resume;
  if (requetes.etat === "non_faite") return "Requêtes certifiées non relancées (délai dépassé)";
  if (requetes.etat === "erreur") return "Requêtes certifiées non relancées (erreur)";
  return "";
}

/** Compte rendu d'un dépôt (specs 27 et 30) : requêtes certifiées, puis dérive et tests. */
function DetailDepot({
  compteRendu,
  tests,
}: {
  compteRendu: CompteRenduQualite;
  tests: TestContrat[];
}) {
  const lignes = lignesCompteRendu(compteRendu, tests);
  const texteRequetes = ligneRequetesCertifiees(compteRendu.requetes);
  if (lignes.length === 0 && !texteRequetes) return null;
  const bloquants = lignes.filter((l) => l.bloquantEnEchec).length;
  const aCassees = (compteRendu.requetes?.relancees ?? []).some((r) => r.etat === "cassee");
  return (
    <>
      {texteRequetes ? (
        <p className={classes("mt-0.5", aCassees ? "text-error-deep" : "text-mute")}>
          {texteRequetes}
        </p>
      ) : null}
      {lignes.length > 0 ? (
        <details className="mt-0.5" open={bloquants > 0}>
          <summary className={classes("cursor-pointer rounded-sm", focusRing)}>
            {bloquants > 0
              ? `${bloquants} test${bloquants > 1 ? "s" : ""} bloquant${bloquants > 1 ? "s" : ""} en échec, détail`
              : "Dérive et tests, détail"}
          </summary>
          <LignesCompteRendu lignes={lignes} />
        </details>
      ) : null}
    </>
  );
}

export function Sources({
  projet,
  sources,
  contrats,
  onChange,
  onOuvrirParametres,
  feuillesInitiales,
  automatisations,
  qualite,
  onOuvrirSupport,
  avantSortieEdition = (action) => action(),
  liens,
  verifiees,
}: Props) {
  const entree = useRef<HTMLInputElement>(null);
  const [survol, setSurvol] = useState(false);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enAttente, setEnAttente] = useState<ChoixFeuilles[]>(() =>
    (feuillesInitiales ?? []).map((c) => ({ ...c, choisies: [] })),
  );
  const [compteRendu, setCompteRendu] = useState<CompteRenduDepot[] | null>(null);
  // Spec 90 : vérifications déjà montrées avant la dernière action, qui efface l'ancien compte rendu.
  const [vues, setVues] = useState<SourceVerifiee[]>([]);
  const [tablesRedeposees, setTablesRedeposees] = useState<string[]>([]);
  const [arretRejeu, setArretRejeu] = useState<ArretRejeu | null>(null);
  const [rejeuReussi, setRejeuReussi] = useState<string | null>(null);
  const suppression = useSuppression<Profil>(
    (profil) => void agir(() => supprimerSource(projet, profil.table)),
  );

  // Spec 70 : épingle et ordre d'une source. Ni `occupe` ni le compte rendu du dépôt n'en
  // dépendent ; un échec est affiché puis remonte (l'ordre affiché d'avance est annulé).
  async function classer(table: string, etat: EtatLigne) {
    try {
      await definirEtatSource(projet, table, etat);
      setErreur(null);
    } catch (e) {
      setErreur(messageErreur(e));
      throw e;
    } finally {
      await onChange().catch(() => undefined);
    }
  }

  // Spec 71 : archiver retire la source de la liste et garde « Annuler » 5 secondes ; le lien
  // d'en-tête « N archivée(s) » montre les archivées, d'où on les désarchive.
  const [voirArchivees, setVoirArchivees] = useState(false);
  const archivage = useArchivageAnnulable(
    (table, archive) => classer(table, { archive }),
    "Source archivée.",
  );
  const archivees = sources.filter((s) => s.archive === true);
  const vueArchivees = voirArchivees && archivees.length > 0;
  const visibles = sources.filter((s) => (s.archive === true) === vueArchivees);

  function archiver(profil: Profil) {
    if (profil.archive === true)
      void classer(profil.table, { archive: false }).catch(() => undefined);
    else void archivage.archiver(profil.table, profil.fichier).catch(() => undefined);
  }

  function effacerComptesRendus() {
    setCompteRendu(null);
    setVues(verifiees ?? []);
  }

  async function agir(action: () => Promise<unknown>) {
    setOccupe(true);
    setErreur(null);
    effacerComptesRendus();
    try {
      await action();
      await onChange();
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  function enregistrerDepots(rendu: CompteRenduDepot[]) {
    const ajoutees = rendu.flatMap((r) => (r.ajoute && r.table ? [r.table] : []));
    if (ajoutees.length > 0) {
      setTablesRedeposees((liste) => [...new Set([...liste, ...ajoutees])]);
    }
    setCompteRendu(rendu);
  }

  async function lancerRejeu(automatisationId: string, corrections: Record<string, string> = {}) {
    setOccupe(true);
    setErreur(null);
    setArretRejeu(null);
    setRejeuReussi(null);
    try {
      const resultat = await rejouer(projet, automatisationId, corrections);
      await onChange();
      if (resultat.etat === "publie") {
        // Retour visible même sans rappel d'ouverture du support.
        setRejeuReussi(
          `Rejeu terminé : « ${resultat.fiche.titre} », version ${resultat.fiche.version}.`,
        );
        onOuvrirSupport?.(resultat.fiche);
      } else {
        setArretRejeu({ automatisation: automatisationId, resultat });
      }
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  // Spec 22 : un refus n'arrête pas les fichiers suivants ; la liste est relue dans tous les cas
  // (`agir`), et le compte rendu dit ce que chaque fichier a donné.
  function deposer(fichiers: File[]) {
    if (fichiers.length === 0) return;
    void agir(async () => {
      const rendu = await deposerSources(projet, fichiers);
      const aChoisir = rendu.flatMap((r, i): ChoixFeuilles[] => {
        const fichier = fichiers[i];
        return r.feuilles && fichier ? [{ fichier, feuilles: r.feuilles, choisies: [] }] : [];
      });
      if (aChoisir.length > 0) setEnAttente((liste) => [...liste, ...aChoisir]);
      enregistrerDepots(rendu);
    });
  }

  /** Spec 90 : un refus remonte au formulaire, qui garde le chemin saisi. */
  async function lier(chemin: string) {
    setOccupe(true);
    setErreur(null);
    effacerComptesRendus();
    try {
      const profil = await lierSource(projet, chemin);
      enregistrerDepots([
        {
          fichier: profil.fichier,
          ajoute: true,
          message: "lié",
          lie: true,
          table: profil.table,
          ...(profil.compte_rendu ? { compteRendu: profil.compte_rendu } : {}),
        },
      ]);
      await onChange();
    } finally {
      setOccupe(false);
    }
  }

  // Spec 90 : mises à jour et erreurs des sources liées, dans le même compte rendu qu'un dépôt.
  // Pour une même source, la vérification est plus récente que le dépôt : elle le remplace.
  // Lien retiré ailleurs (fichier joint dans la conversation, spec 91) : ces messages sont faux.
  const lienRetire = (table?: string) =>
    liens !== undefined && table !== undefined && !(table in liens);
  const nouvelles = (verifiees ?? []).filter(
    (v) => v.etat !== "a_jour" && !vues.includes(v) && !lienRetire(v.table),
  );
  const rendus: CompteRenduDepot[] = [
    ...nouvelles.map((v) => ({
      // Le message d'une erreur nomme déjà le fichier.
      fichier:
        v.etat === "actualisee"
          ? (sources.find((s) => s.table === v.table)?.fichier ?? v.table)
          : "",
      ajoute: v.etat === "actualisee",
      message: v.message,
      table: v.table,
      ...(v.source?.compte_rendu ? { compteRendu: v.source.compte_rendu } : {}),
    })),
    ...(compteRendu ?? []).filter(
      (r) => !nouvelles.some((v) => v.table === r.table) && !(r.lie && lienRetire(r.table)),
    ),
  ];

  function importerFeuilles(attente: ChoixFeuilles) {
    // Même règle qu'au dépôt : une feuille refusée n'arrête pas les suivantes.
    void agir(async () => {
      const rendu = await deposerFeuilles(projet, attente.fichier, attente.choisies);
      setEnAttente((liste) => liste.filter((a) => a !== attente));
      enregistrerDepots(rendu);
    });
  }

  function basculerFeuille(attente: ChoixFeuilles, nom: string, cochee: boolean) {
    setEnAttente((liste) =>
      liste.map((a) =>
        a === attente
          ? {
              ...a,
              choisies: cochee ? [...a.choisies, nom] : a.choisies.filter((n) => n !== nom),
            }
          : a,
      ),
    );
  }

  function surDepot(event: DragEvent) {
    event.preventDefault();
    setSurvol(false);
    deposer([...event.dataTransfer.files]);
  }

  return (
    <SectionRepliable
      cle="sources"
      titre="Sources"
      ouverteParDefaut
      compteur={sources.length - archivees.length}
      entete={
        <LienArchives
          nombre={archivees.length}
          feminin
          actif={vueArchivees}
          onBasculer={() => setVoirArchivees(!vueArchivees)}
        />
      }
    >
      {visibles.length > 0 ? (
        <GroupeLignes
          libelle={vueArchivees ? "Sources archivées" : "Sources"}
          lignes={visibles.map((profil) => ({ ...profil, id: profil.table }))}
          activite={activiteSource}
          triable={!vueArchivees}
          onClasser={classer}
          rendre={(profil) => {
            const eligibles = (automatisations ?? []).filter(
              (a) =>
                a.sources_plus_recentes === true ||
                (tablesRedeposees.includes(profil.table) && a.sources_plus_recentes !== false),
            );
            // Spec 71 : pas de rejeu proposé dans la vue des archivées ; ailleurs, une
            // automatisation qui lit une archivée est marquée non rejouable.
            const propositions =
              eligibles.length > 0 && !vueArchivees
                ? propositionsPourSource(
                    profil.table,
                    eligibles,
                    qualite,
                    contrats,
                    archivees.map((s) => s.table),
                  )
                : undefined;
            return (
              <Source
                key={profil.table}
                profil={profil}
                completude={contrats?.[profil.table]?.completude}
                occupe={occupe}
                onSupprimer={() => suppression.demander(profil)}
                onEpingler={() =>
                  void classer(profil.table, { epingle: profil.epingle !== true }).catch(
                    () => undefined,
                  )
                }
                onArchiver={() => archiver(profil)}
                cheminLie={liens?.[profil.table]?.chemin_fichier}
                onDelier={() => void agir(() => delierSource(projet, profil.table))}
                onOuvrirContrat={
                  onOuvrirParametres
                    ? () => onOuvrirParametres(LIENS_DIRECTS.completude)
                    : undefined
                }
                onPolarite={(table, colonne, polarite) =>
                  void agir(() => definirPolarite(projet, table, colonne, polarite))
                }
                propositions={propositions}
                onRejouer={(id) => avantSortieEdition(() => void lancerRejeu(id))}
                onOuvrirAutomatisations={
                  onOuvrirParametres
                    ? () => onOuvrirParametres(LIENS_DIRECTS.automatisationCreee)
                    : undefined
                }
              />
            );
          }}
        />
      ) : vueArchivees ? (
        <p className="text-body-sm text-mute">Aucune source archivée.</p>
      ) : (
        <p className="text-body-sm text-mute">
          {archivees.length > 0
            ? "Toutes les sources sont archivées."
            : "Aucune source. Ajoute un fichier CSV, TSV, Excel (.xlsx) ou Parquet."}
        </p>
      )}
      <BandeauAnnuler bandeau={archivage.bandeau} onAnnuler={() => void archivage.annuler()} />
      {enAttente.map((attente, rang) => (
        <fieldset
          // Deux classeurs peuvent porter le même nom : le rang les distingue.
          key={`${attente.fichier.name}-${rang}`}
          className="grid gap-2 rounded-md border border-hairline p-3"
        >
          <legend className="px-1 text-body-sm-strong text-ink">
            Feuilles de {attente.fichier.name}
          </legend>
          <p className="text-caption text-mute">
            Ce classeur a plusieurs feuilles. Coche celles à importer : chacune devient une source.
          </p>
          <ul className="grid gap-1">
            {attente.feuilles.map((feuille) => (
              <li key={feuille.nom}>
                <label className="flex items-center gap-2 text-body-sm text-ink">
                  <input
                    type="checkbox"
                    checked={attente.choisies.includes(feuille.nom)}
                    disabled={occupe}
                    onChange={(event) =>
                      basculerFeuille(attente, feuille.nom, event.target.checked)
                    }
                  />
                  <span className="min-w-0 flex-1 truncate">{feuille.nom}</span>
                  <span className="text-caption text-mute">
                    {pluriel(feuille.lignes, "ligne")}, {pluriel(feuille.colonnes, "colonne")}
                  </span>
                </label>
              </li>
            ))}
          </ul>
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              disabled={occupe || attente.choisies.length === 0}
              onClick={() => importerFeuilles(attente)}
            >
              Importer {attente.choisies.length > 1 ? "les feuilles" : "la feuille"}
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={occupe}
              onClick={() => setEnAttente((liste) => liste.filter((a) => a !== attente))}
            >
              Annuler
            </Button>
          </div>
        </fieldset>
      ))}
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setSurvol(true);
        }}
        onDragLeave={() => setSurvol(false)}
        onDrop={surDepot}
        className={cn(
          "grid justify-items-start gap-1 rounded-md border border-dashed border-hairline-strong p-3 transition-colors motion-reduce:transition-none",
          survol && "border-ink bg-canvas-soft",
        )}
      >
        <input
          ref={entree}
          type="file"
          accept=".csv,.tsv,.xlsx,.parquet"
          multiple
          hidden
          aria-label="Choisir des fichiers à ajouter comme sources"
          onChange={(event) => {
            deposer([...(event.target.files ?? [])]);
            event.target.value = "";
          }}
        />
        <Button
          type="button"
          variant="outline"
          disabled={occupe}
          onClick={() => entree.current?.click()}
        >
          <Upload aria-hidden />
          {occupe ? "Lecture en cours" : "Ajouter une source"}
        </Button>
        <p className="text-caption text-mute">
          ou glisse un fichier CSV, TSV, Excel ou Parquet ici
        </p>
      </div>
      <LierFichier occupe={occupe} onLier={lier} />
      {/* Région annoncée, toujours présente et avec une boîte (WebKit perd le rôle d'un élément
          `display: contents`) : un lecteur d'écran lit le compte rendu à son arrivée. Vide, sa
          marge négative annule l'écart de la grille (`gap-2`). */}
      <div role="status" className="empty:-mt-2">
        {rendus.length > 0 ? (
          <ul aria-label="Compte rendu du dépôt" className="grid gap-0.5 text-caption">
            {rendus.map((r, rang) => (
              <li
                // Deux fichiers peuvent porter le même nom : le rang les distingue.
                key={`${r.fichier}-${rang}`}
                className={classes(
                  "break-words",
                  r.ajoute || r.feuilles ? "text-body" : "text-error-deep",
                )}
              >
                {r.fichier ? (
                  <>
                    <span className="font-medium">{r.fichier}</span> :{" "}
                  </>
                ) : null}
                {r.message}
                {/* Spec 71 : un redépôt ne désarchive pas en silence ; on le dit. */}
                {r.ajoute &&
                r.table &&
                sources.some((s) => s.table === r.table && s.archive === true) ? (
                  <span className="block text-warning-deep">
                    La source « {r.table} » est archivée : désarchive-la pour l'utiliser.
                  </span>
                ) : null}
                {r.compteRendu ? (
                  <DetailDepot
                    compteRendu={r.compteRendu}
                    tests={(r.table && contrats?.[r.table]?.contrat.tests) || []}
                  />
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
      {arretRejeu ? (
        <CompteRenduRejeu
          arret={arretRejeu}
          occupe={occupe}
          onRejouerAvecCorrections={(id, corrections) =>
            avantSortieEdition(() => void lancerRejeu(id, corrections))
          }
          onFermer={() => setArretRejeu(null)}
        />
      ) : null}
      {rejeuReussi ? (
        <p role="status" className="text-body-sm text-ink">
          {rejeuReussi}
        </p>
      ) : null}
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
      <ConfirmationSuppression suppression={suppression} genre="source" nom={(p) => p.fichier} />
    </SectionRepliable>
  );
}
