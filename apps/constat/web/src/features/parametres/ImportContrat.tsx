import { useRef, useState, type Dispatch, type SetStateAction } from "react";
import { Upload } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  definirContrat,
  definirTermes,
  enBase64,
  importerContrat,
  ouvrirProjet,
  type Contrat,
  type PropositionImportContrat,
  type TermeGlossaire,
} from "@/lib/projets";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import {
  appliquerSelectionImport,
  appliquerSynonymesImport,
  decideParUtilisateur,
  elementsImportARelire,
  estElementSynonymes,
  estTestDejaPresent,
  libelleElementImport,
  raisonImportBloque,
  texteValeurImport,
  toucheAuContrat,
} from "./relectureImport";
import { avecChoix, type ChoixRelecture } from "./relecture";

export interface RelectureImport {
  proposition: PropositionImportContrat;
  nomFichier: string;
  choix: ChoixRelecture;
}

interface Props {
  projet: string;
  table: string;
  /** Contrat ENREGISTRÉ de la source (pas le brouillon), avec ses tests du serveur. */
  contrat: Contrat;
  /** Glossaire du projet : les synonymes importés s'y ajoutent. */
  termes: TermeGlossaire[];
  /** La fiche de la source a des modifications non enregistrées : l'import est bloqué. */
  brouillonModifie: boolean;
  /** Une autre action de la rubrique est en cours. */
  occupe: boolean;
  /** Tenue par le parent : elle survit à l'ouverture d'une colonne, qui démonte ce composant. */
  relecture: RelectureImport | null;
  setRelecture: Dispatch<SetStateAction<RelectureImport | null>>;
  /** Appelé après l'application, pour relire le projet. */
  onApplique: () => Promise<void>;
  /** Abandonne les modifications de la fiche (la phrase de blocage le propose). */
  onAbandonner?: () => void;
}

/**
 * « Importer un contrat » (spec 53) : un fichier ODCS ou dbt devient une proposition, relue champ
 * par champ. Rien n'est écrit avant « Appliquer la sélection » ; un champ déjà rempli ou décidé
 * par l'utilisateur est décoché. Tout texte du fichier est rendu en texte brut.
 */
export function ImportContrat({
  projet,
  table,
  contrat,
  termes,
  brouillonModifie,
  occupe,
  relecture,
  setRelecture,
  onApplique,
  onAbandonner,
}: Props) {
  const champFichier = useRef<HTMLInputElement>(null);
  const [travail, setTravail] = useState<"lecture" | "ecriture" | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [statut, setStatut] = useState("");

  const raisonBloque = raisonImportBloque(brouillonModifie);
  const bloque = occupe || travail !== null || raisonBloque !== null;
  // Recalculés sur le contrat du moment : il a pu changer depuis la lecture du fichier.
  const elements = relecture
    ? avecChoix(
        elementsImportARelire(contrat, relecture.proposition, { table, termes }),
        relecture.choix,
      )
    : [];

  async function lire(fichier: File) {
    setTravail("lecture");
    setErreur(null);
    setStatut("");
    setRelecture(null);
    try {
      const proposition = await importerContrat(
        projet,
        table,
        fichier.name,
        await enBase64(fichier),
      );
      setRelecture({ proposition, nomFichier: fichier.name, choix: {} });
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setTravail(null);
    }
  }

  async function appliquer() {
    if (!relecture) return;
    setTravail("ecriture");
    setErreur(null);
    try {
      if (toucheAuContrat(elements)) {
        const suivant = appliquerSelectionImport(contrat, elements);
        await definirContrat(projet, table, suivant, "import");
      }
      if (elements.some((e) => e.coche && estElementSynonymes(e))) {
        // Liste relue : l'agent a pu ajouter un terme depuis la lecture du fichier.
        const { termes: courants } = await ouvrirProjet(projet);
        const libelles = Object.fromEntries(contrat.colonnes.map((c) => [c.nom, c.libelle]));
        const glossaire = appliquerSynonymesImport({ table, termes: courants }, elements, libelles);
        if (glossaire) await definirTermes(projet, glossaire);
      }
      // Le projet relu rend le contrat du serveur : la fiche (intacte) repart de lui.
      await onApplique();
      setRelecture(null);
      setStatut("Import appliqué. Les champs importés restent à confirmer.");
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setTravail(null);
    }
  }

  const cochees = elements.filter((e) => e.coche).length;

  return (
    <section aria-labelledby="titre-import-contrat" className="grid gap-2">
      <h3 id="titre-import-contrat" className="text-body-sm-strong text-ink">
        Importer un contrat
      </h3>
      <div className="flex flex-wrap items-center gap-2">
        <input
          ref={champFichier}
          type="file"
          accept=".yaml,.yml,.json"
          aria-label={`Fichier de contrat à importer pour ${table} (ODCS ou dbt)`}
          className="sr-only"
          tabIndex={-1}
          onChange={(event) => {
            const fichier = event.target.files?.[0];
            // Vidé pour que le même fichier puisse être choisi de nouveau.
            event.target.value = "";
            if (fichier) void lire(fichier);
          }}
        />
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={bloque}
          onClick={() => champFichier.current?.click()}
        >
          <Upload aria-hidden />
          Importer un contrat (ODCS ou dbt)
        </Button>
        <span className="text-caption text-mute">
          Fichier .yaml, .yml ou .json. Rien n'est écrit avant ta confirmation.
        </span>
      </div>
      <div role="status" aria-live="polite" className="text-caption text-mute">
        {travail === "lecture"
          ? "Lecture du fichier"
          : travail === "ecriture"
            ? "Application de l'import"
            : statut}
      </div>
      {raisonBloque ? (
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-caption text-mute">{raisonBloque}</p>
          {onAbandonner ? (
            <Button type="button" variant="outline" size="sm" onClick={onAbandonner}>
              Abandonner les modifications
            </Button>
          ) : null}
        </div>
      ) : null}
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}

      {relecture ? (
        <div
          role="group"
          aria-label="Relecture de l'import"
          className="grid gap-3 rounded-md border border-hairline p-3"
        >
          <p className="text-body-sm text-ink">
            Proposition tirée de{" "}
            <span className="font-mono text-caption-mono">{relecture.nomFichier}</span>. Un texte
            déjà rempli est décoché, comme la clé et « sensible » quand tu les as décidés toi-même.
            Les synonymes rejoignent le glossaire.
          </p>
          {elements.length === 0 ? (
            <p className="text-body-sm text-mute">Le fichier ne propose rien de nouveau.</p>
          ) : (
            <ul aria-label="Champs proposés par l'import" className="grid gap-2">
              {elements.map((element) => {
                const doublon = estTestDejaPresent(contrat, element);
                const utilisateur = decideParUtilisateur(contrat, element.chemin);
                return (
                  <li
                    key={element.chemin}
                    className="grid gap-1 border-t border-hairline pt-2 first:border-t-0 first:pt-0"
                  >
                    <label className="flex items-center gap-2 text-body-sm-strong text-ink">
                      <input
                        type="checkbox"
                        checked={element.coche}
                        disabled={bloque || doublon}
                        onChange={(event) =>
                          setRelecture((r) =>
                            r
                              ? {
                                  ...r,
                                  choix: {
                                    ...r.choix,
                                    [element.chemin]: {
                                      actuel: element.actuel,
                                      coche: event.target.checked,
                                    },
                                  },
                                }
                              : null,
                          )
                        }
                        className={classes("size-4 accent-primary", focusRing)}
                      />
                      {libelleElementImport(element.chemin)}
                    </label>
                    <dl className="grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 pl-6 text-caption">
                      {doublon ? null : (
                        <>
                          <dt className="text-mute">Actuel</dt>
                          <dd className="min-w-0 break-words text-ink">
                            {texteValeurImport(element.actuel)}
                          </dd>
                        </>
                      )}
                      <dt className="text-mute">Proposé</dt>
                      <dd className="min-w-0 break-words text-ink">
                        {texteValeurImport(element.propose)}
                      </dd>
                    </dl>
                    {doublon ? (
                      <p className="pl-6 text-caption text-mute">
                        Déjà au contrat : ce test ne sera pas ajouté une seconde fois.
                      </p>
                    ) : null}
                    {utilisateur ? (
                      <p className="pl-6 text-caption text-mute">
                        Tu as décidé ce champ : décoché par défaut.
                      </p>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          )}
          {relecture.proposition.rejets.length > 0 ? (
            <div className="grid gap-1">
              <p className="text-caption text-mute">Non repris du fichier</p>
              <ul aria-label="Éléments du fichier non repris" className="grid gap-0.5">
                {relecture.proposition.rejets.map((rejet, index) => (
                  <li key={`${index}:${rejet}`} className="text-caption text-mute">
                    {rejet}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              disabled={bloque || cochees === 0}
              onClick={() => void appliquer()}
            >
              Appliquer la sélection
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={occupe || travail !== null}
              onClick={() => setRelecture(null)}
            >
              Annuler
            </Button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
