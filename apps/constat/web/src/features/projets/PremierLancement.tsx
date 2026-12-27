import { useEffect, useId, useRef, useState, type DragEvent } from "react";
import { Database, FileUp, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { ChoixModeleDefaut } from "@/features/modeleDefaut/ChoixModeleDefaut";
import { etatDefaut } from "@/features/modeleDefaut/modeleDefaut";
import type { CibleParametres } from "@/features/parametres/rubriques";
import {
  creerExemple,
  creerExempleRiche,
  listerModeles,
  type FicheProjet,
  type ListeModeles,
} from "@/lib/projets";
import { classes, messageErreur } from "@/lib/ui";
import {
  chargerDiagnostic,
  deposerSurAccueil,
  etatDesActions,
  resumerControles,
  suiteDeDepotAccueil,
  type EtatDiagnostic,
  type SuiteDepot,
} from "./accueil";
import { EtatDuPoste } from "./EtatDuPoste";
import { NouveauProjet } from "./NouveauProjet";
import { PastilleExemple } from "./PastilleExemple";

interface Props {
  projets: FicheProjet[];
  onChoisir: (id: string) => void;
  onCreer: (nom: string) => Promise<void>;
  /** Un projet vient d'être créé (exemple, dépôt) : à lister et ouvrir, avec ce qu'il reste à montrer. */
  onAdopter: (fiche: FicheProjet, suite?: SuiteDepot) => Promise<void>;
  /** « Réessayer » : le diagnostic se relit ici, les projets chez le parent. */
  onReessayer?: () => void;
  /** La fenêtre Paramètres est ouverte : modèles et diagnostic se relisent à sa fermeture. */
  parametresOuverts?: boolean;
  onOuvrirParametres?: (rubrique: string, cible?: CibleParametres) => void;
}

const ETAPES = [
  "Dépose un fichier de données.",
  "Pose tes questions à l'agent.",
  "Obtiens un support brandé et vérifié.",
];

export function PremierLancement({
  projets,
  onChoisir,
  onCreer,
  onAdopter,
  onReessayer,
  parametresOuverts = false,
  onOuvrirParametres,
}: Props) {
  const [diagnostic, setDiagnostic] = useState<EtatDiagnostic | null>(null);
  // Spec 94 : lu avec le diagnostic, pour que la carte et la ligne « Clé de modèle » s'accordent.
  const [catalogue, setCatalogue] = useState<ListeModeles | null>(null);
  const [occupe, setOccupe] = useState<string | null>(null);
  const [progressionRiche, setProgressionRiche] = useState<string | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [survol, setSurvol] = useState(false);
  const entree = useRef<HTMLInputElement>(null);
  const idRaison = useId();

  const [essai, setEssai] = useState(0);

  useEffect(() => {
    if (parametresOuverts) return;
    let annule = false;
    void Promise.all([chargerDiagnostic(), listerModeles().catch(() => null)]).then(
      ([etat, liste]) => {
        if (annule) return;
        setDiagnostic(etat);
        setCatalogue(liste);
      },
    );
    return () => {
      annule = true;
    };
  }, [essai, parametresOuverts]);

  function reessayer() {
    setDiagnostic(null);
    setEssai((n) => n + 1);
    onReessayer?.();
  }

  const actions =
    diagnostic?.statut === "ok"
      ? etatDesActions(diagnostic.controles)
      : {
          exemple: false,
          depot: false,
          raison:
            diagnostic?.statut === "injoignable"
              ? `${diagnostic.message}. ${diagnostic.remede}`
              : "Vérification en cours.",
        };
  const creationEnCours = occupe !== null || progressionRiche !== null;
  const libre = actions.depot && !creationEnCours;

  async function essayerExemple() {
    setOccupe("Création de l'exemple…");
    setErreur(null);
    try {
      await onAdopter(await creerExemple());
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(null);
    }
  }

  async function essayerExempleRiche() {
    setProgressionRiche("Génération des données…");
    setErreur(null);
    try {
      await onAdopter(await creerExempleRiche(setProgressionRiche));
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setProgressionRiche(null);
    }
  }

  async function deposer(fichiers: File[]) {
    if (!libre) {
      setErreur(actions.raison ?? "Un dépôt est déjà en cours.");
      return;
    }
    setOccupe("Création du projet…");
    setErreur(null);
    try {
      const { projet, comptes } = await deposerSurAccueil(fichiers);
      await onAdopter(projet, suiteDeDepotAccueil(fichiers, comptes));
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(null);
    }
  }

  function surDepot(event: DragEvent) {
    event.preventDefault();
    setSurvol(false);
    void deposer(Array.from(event.dataTransfer.files));
  }

  // Spec 94 : la carte dit déjà ce qu'il manque au modèle, sa ligne du diagnostic ferait doublon.
  const carteModele = etatDefaut(catalogue) !== null;
  const resume =
    diagnostic?.statut === "ok"
      ? resumerControles(
          carteModele
            ? diagnostic.controles.filter((c) => c.id !== "cle_modele")
            : diagnostic.controles,
        )
      : null;
  // Spec 107 : l'état du poste ferme la page, sauf s'il empêche de travailler.
  const posteEnErreur =
    diagnostic?.statut === "injoignable" ||
    (resume?.deplies.some((c) => c.etat === "erreur") ?? false);
  const poste = (
    <EtatDuPoste
      diagnostic={diagnostic}
      resume={resume}
      carteModele={carteModele}
      onReessayer={reessayer}
    />
  );

  return (
    <div className="h-full overflow-y-auto p-6">
      <div className="mx-auto grid w-full max-w-xl grid-cols-1 gap-6 py-8">
        <div className="grid gap-3">
          <h1 className="text-display-md text-ink">Constat</h1>
          <ol className="grid gap-1 text-body-md text-body">
            {ETAPES.map((etape, i) => (
              <li key={etape} className="flex gap-2">
                <span className="text-body-md-strong text-ink">{i + 1}.</span>
                {etape}
              </li>
            ))}
          </ol>
        </div>

        <ChoixModeleDefaut
          catalogue={catalogue}
          onChoisi={() => setEssai((n) => n + 1)}
          onOuvrirParametres={onOuvrirParametres}
        />

        {posteEnErreur ? poste : null}

        {projets.length > 0 ? (
          <section aria-labelledby="titre-existants" className="grid gap-2">
            <h2 id="titre-existants" className="text-body-sm-strong text-ink">
              Tes projets
            </h2>
            <ul className="grid gap-1">
              {projets.map((projet) => (
                <li key={projet.id}>
                  <button
                    type="button"
                    onClick={() => onChoisir(projet.id)}
                    className="flex w-full items-center gap-2 rounded-sm px-2 py-1 text-left text-body-sm outline-none hover:bg-canvas-soft-2 focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
                  >
                    <span className="min-w-0 flex-1 truncate">{projet.nom}</span>
                    {projet.exemple ? <PastilleExemple /> : null}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        <section
          aria-labelledby="titre-demarrer"
          onDragOver={(event) => {
            event.preventDefault();
            if (libre) setSurvol(true);
          }}
          onDragLeave={() => setSurvol(false)}
          onDrop={surDepot}
          className={classes(
            "grid gap-3 rounded-md border border-dashed p-4 motion-safe:transition-colors",
            survol ? "border-ring bg-canvas-soft-2" : "border-hairline-strong",
          )}
        >
          <h2 id="titre-demarrer" className="text-body-sm-strong text-ink">
            Commencer
          </h2>
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              disabled={!actions.exemple || creationEnCours}
              aria-describedby={actions.raison ? idRaison : undefined}
              onClick={() => void essayerExemple()}
            >
              <Sparkles aria-hidden />
              Essayer avec un exemple
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={!actions.exemple || creationEnCours}
              aria-describedby={actions.raison ? idRaison : undefined}
              data-exemple-riche=""
              onClick={() => void essayerExempleRiche()}
            >
              <Database aria-hidden />
              {progressionRiche ?? "Exemple riche (plus d'un million de lignes)"}
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={!libre}
              aria-describedby={actions.raison ? idRaison : undefined}
              onClick={() => entree.current?.click()}
            >
              <FileUp aria-hidden />
              Déposer un fichier
            </Button>
            <input
              ref={entree}
              type="file"
              multiple
              hidden
              accept=".csv,.tsv,.xlsx,.parquet"
              aria-label="Fichiers de données"
              onChange={(event) => {
                const fichiers = Array.from(event.target.files ?? []);
                event.target.value = "";
                void deposer(fichiers);
              }}
            />
          </div>
          <p className="text-body-sm text-mute">
            Ou glisse ici un fichier .csv, .tsv, .xlsx ou .parquet : il crée le projet.
          </p>
          {actions.raison ? (
            <p id={idRaison} className="text-body-sm text-body">
              {actions.raison}
            </p>
          ) : null}
          <div role="status" className="min-h-5 text-body-sm text-mute">
            {occupe}
          </div>
          {erreur ? (
            <p role="alert" className="text-body-sm text-error-deep">
              {erreur}
            </p>
          ) : null}
        </section>

        <section aria-labelledby="titre-nouveau" className="grid gap-2">
          <h2 id="titre-nouveau" className="text-body-sm-strong text-ink">
            Nouveau projet
          </h2>
          <NouveauProjet onCreer={onCreer} ouvert />
        </section>

        {posteEnErreur ? null : poste}
      </div>
    </div>
  );
}
