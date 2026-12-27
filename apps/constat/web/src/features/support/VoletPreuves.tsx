import { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronRight,
  FileText,
  Info,
  ShieldAlert,
  ShieldCheck,
  TriangleAlert,
} from "lucide-react";
import {
  ConfirmationSuppression,
  RetourSuppression,
  useSuppression,
} from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  confirmationRetrait,
  estCertifiee,
  type MessageFil,
} from "@/features/parametres/certifiees";
import { FicheCertification, useCertification } from "@/features/parametres/FicheCertification";
import { etatLocal } from "@/lib/etatInterface";
import type {
  AnalyseLue,
  PreuvesDisponibles,
  RequeteCertifiee,
  ResultatPreuves,
} from "@/lib/projets";
import { certifierRequete, estPreuvesNonDisponibles, retirerCertification } from "@/lib/projets";
import { APPARAIT_TARD, classes, focusRing, messageErreur } from "@/lib/ui";
import { LIENS_DIRECTS, type OuvrirParametres } from "@/features/parametres/rubriques";
import { RelectureSupport } from "./RelectureSupport";
import type { EtatTextes } from "./etatTextes";
import type { RemarqueRelecture } from "./relecture";
import {
  attacherCitations,
  groupesDePreuves,
  libelleChampPreuve,
  libelleGroupePreuves,
  libelleNatureSens,
  libelleOutils,
  type AnalyseProvenance,
  type Eclairage,
  type EtatPreuve,
  type Reserve,
} from "./preuves";
import { formaterDateHeure as formaterDateHeureCommun } from "@/lib/format";
import { BlocRequeteSql } from "./BlocRequeteSql";
import { TableauAnalyse } from "./TableauAnalyse";

export type EtatLecturePreuves =
  | { etat: "chargement" }
  | { etat: "pret"; resultat: ResultatPreuves }
  | { etat: "erreur"; message: string };

interface Props {
  lecture: EtatLecturePreuves;
  /** Identifiant du projet courant ; à défaut, le dernier projet ouvert est relu. */
  projet?: string;
  /** Requêtes certifiées actuelles du projet (spec 30). */
  certifiees?: RequeteCertifiee[];
  /** Messages de la conversation courante pour préremplir la question (spec 30). */
  messages?: MessageFil[];
  /** Appelé après certification ou retrait pour relire le projet. */
  onCertificationChange?: () => void;
  /** Relecture à la demande (spec 52) : support affiché, et ses actions sur une remarque. */
  relecture?: {
    support: string;
    version: number;
    /** Lecture des textes de la version : sans `rejeu.json` ou en panne, la relecture est refusée. */
    etatTextes: EtatTextes;
    onAllerDiapositive: (remarque: RemarqueRelecture) => void;
    onModifierTexte: (remarque: RemarqueRelecture) => void;
  };
  /** Ouvre une rubrique des Paramètres (lien d'un chiffre repris d'un document, spec 51). */
  onOuvrirParametres?: OuvrirParametres;
}

const STYLES_ETAT: Record<EtatPreuve, { libelle: string; classe: string }> = {
  retrouve: { libelle: "Retrouvé", classe: "bg-link-bg-soft text-link-deep" },
  exempte: { libelle: "Exempté", classe: "bg-canvas-soft-2 text-body" },
  absent: { libelle: "Non vérifié", classe: "bg-error-soft text-error-deep" },
  cite: { libelle: "Repris d'un document", classe: "bg-link-bg-soft text-link-deep" },
};

function IconeEtat({ etat }: { etat: EtatPreuve }) {
  if (etat === "retrouve") return <Check aria-hidden className="size-3 shrink-0" />;
  if (etat === "cite") return <FileText aria-hidden className="size-3 shrink-0" />;
  if (etat === "exempte") return <Info aria-hidden className="size-3 shrink-0" />;
  return <ShieldAlert aria-hidden className="size-3 shrink-0" />;
}

function formaterDateHeure(iso: string | null): string | null {
  return iso ? formaterDateHeureCommun(iso) : null;
}

function formaterDateJour(iso: string | null): string | null {
  if (!iso) return null;
  const match = /^(\d{4}-\d{2}-\d{2})/.exec(iso);
  const date = new Date(match ? `${match[1]}T00:00:00Z` : iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("fr-FR", { dateStyle: "medium", timeZone: "UTC" });
}

function lignesChoix(choix: AnalyseLue["choix"]): { cle: string; valeurs: string[] }[] {
  const sortie: { cle: string; valeurs: string[] }[] = [];
  const libelles: Record<string, string> = {
    tables: "Tables",
    filtres: "Filtres",
    groupes: "Groupes",
    agregats: "Agrégats",
  };
  for (const [cle, brut] of Object.entries(choix ?? {})) {
    if (Array.isArray(brut)) {
      const valeurs = brut.map(String).filter((v) => v.trim() !== "");
      if (valeurs.length > 0) sortie.push({ cle: libelles[cle] ?? cle, valeurs });
    } else if (typeof brut === "string" && brut.trim() !== "") {
      sortie.push({ cle: libelles[cle] ?? cle, valeurs: [brut.trim()] });
    }
  }
  return sortie;
}

function CarteAnalyse({
  analyse,
  reserves = [],
  eclairages = [],
  provenance,
  projet,
  certifiees,
  messages,
  onCertificationChange,
}: {
  analyse: AnalyseLue;
  /** Spec 74 : les réserves et éclairages de cette analyse (ni hypothèse ni consigne). */
  reserves?: Reserve[];
  eclairages?: Eclairage[];
  provenance?: AnalyseProvenance;
  projet?: string;
  certifiees?: RequeteCertifiee[];
  messages?: MessageFil[];
  onCertificationChange?: () => void;
}) {
  const choix = lignesChoix(analyse.choix);
  const calculee = formaterDateHeure(provenance?.calculee_le ?? null);
  const [statutLocal, setStatutLocal] = useState<boolean | null>(null);
  const [retraitEnCours, setRetraitEnCours] = useState(false);
  const [erreurCertification, setErreurCertification] = useState<string | null>(null);
  const titreRef = useRef<HTMLHeadingElement>(null);
  const boutonCertifierRef = useRef<HTMLButtonElement>(null);
  const actif = useRef(true);
  useEffect(() => {
    actif.current = true;
    return () => {
      actif.current = false;
    };
  }, []);

  const obtenirProjet = () => projet ?? etatLocal().dernierProjet ?? undefined;

  const certification = useCertification(async (id, question) => {
    const projetCible = obtenirProjet();
    if (!projetCible) throw new Error("Aucun projet ouvert.");
    await certifierRequete(projetCible, id, question);
    if (actif.current) {
      setStatutLocal(true);
      setErreurCertification(null);
      onCertificationChange?.();
    }
  });

  const retrait = useSuppression<string>(async (id) => {
    const projetCible = obtenirProjet();
    if (!projetCible) {
      setErreurCertification("Aucun projet ouvert.");
      return;
    }
    setRetraitEnCours(true);
    setErreurCertification(null);
    try {
      await retirerCertification(projetCible, id);
      if (actif.current) {
        setStatutLocal(false);
        onCertificationChange?.();
      }
    } catch (e) {
      if (actif.current) setErreurCertification(messageErreur(e));
    } finally {
      if (actif.current) setRetraitEnCours(false);
    }
  });

  const analyseCertifiee =
    statutLocal ??
    (certifiees ? estCertifiee(certifiees, analyse.id) : Boolean(provenance?.certifiee));

  return (
    <article className="grid min-w-0 gap-2.5 rounded-md border border-hairline bg-canvas p-3 *:min-w-0">
      <div className="grid gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h4
            ref={titreRef}
            tabIndex={-1}
            className={classes("rounded-sm font-mono text-caption-mono text-ink", focusRing)}
          >
            {analyse.transformation ? `${analyse.id} (${analyse.transformation})` : analyse.id}
          </h4>
          {analyseCertifiee ? (
            <>
              <span className="inline-flex items-center gap-1 rounded-sm bg-link-bg-soft px-1.5 py-0.5 text-caption text-link-deep">
                <ShieldCheck aria-hidden className="size-3" />
                Certifiée
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                disabled={retraitEnCours}
                aria-label={`Retirer la certification de ${analyse.id}`}
                onClick={() => retrait.demander(analyse.id)}
              >
                Retirer
              </Button>
            </>
          ) : (
            <Button
              ref={boutonCertifierRef}
              type="button"
              variant="ghost"
              size="sm"
              aria-label={`Certifier l'analyse ${analyse.id}`}
              onClick={() => {
                setErreurCertification(null);
                certification.ouvrir(analyse.id, messages ?? []);
              }}
            >
              <ShieldCheck aria-hidden />
              Certifier
            </Button>
          )}
          {calculee ? <span className="text-caption text-mute">Calculée le {calculee}</span> : null}
        </div>
        {analyse.description ? (
          <p className="text-body-sm text-body">{analyse.description}</p>
        ) : null}
        {erreurCertification ? (
          <p role="alert" className="text-body-sm text-error-deep">
            {erreurCertification}
          </p>
        ) : null}
      </div>

      {reserves.length > 0 ? (
        <div className="grid gap-1 rounded-sm bg-warning-soft p-2.5 text-warning-deep">
          <p className="flex items-center gap-1.5 text-body-sm-strong">
            <TriangleAlert aria-hidden className="size-4 shrink-0" />À vérifier
          </p>
          <ul className="grid list-disc gap-1.5 pl-5 text-body-sm">
            {reserves.map((reserve, index) => (
              <li key={`${reserve.code}-${index}`}>
                <p>{reserve.phrase}</p>
                {reserve.detail ? <p className="text-caption">{reserve.detail}</p> : null}
                {reserve.chiffres.length > 0 ? (
                  <p className="text-caption">Chiffres touchés : {reserve.chiffres.join(", ")}</p>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {eclairages.length > 0 ? (
        <ul className="grid list-disc gap-1 rounded-sm bg-canvas-soft p-2.5 pl-7 text-body-sm text-body">
          {eclairages.map((eclairage, index) => (
            <li key={`${eclairage.code}-${index}`}>
              <p>{eclairage.phrase}</p>
              {eclairage.detail ? (
                <p className="text-caption text-mute">{eclairage.detail}</p>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {choix.length > 0 ? (
        <dl className="grid gap-1 text-body-sm">
          {choix.map((item) => (
            <div key={item.cle} className="flex flex-wrap gap-x-2">
              <dt className="text-caption text-mute">{item.cle} :</dt>
              <dd className="text-body">{item.valeurs.join(", ")}</dd>
            </div>
          ))}
        </dl>
      ) : null}

      <div className="grid gap-1.5 *:min-w-0">
        <BlocRequeteSql sql={analyse.sql} libelleCopie="Copier le SQL" />

        <Collapsible>
          <CollapsibleTrigger
            className={classes(
              "group inline-flex items-center gap-1 rounded-sm py-1 text-body-sm-strong text-ink",
              focusRing,
            )}
          >
            <ChevronRight
              aria-hidden
              className="size-3.5 text-mute transition-transform duration-200 ease-out group-data-[state=open]:rotate-90 motion-reduce:transition-none"
            />
            Tableau ({analyse.lignes.length} {analyse.lignes.length === 1 ? "ligne" : "lignes"})
          </CollapsibleTrigger>
          <CollapsibleContent anime>
            <div className="pt-1.5">
              <TableauAnalyse
                lignes={analyse.lignes}
                colonnes={analyse.colonnes}
                legende={`Tableau de l'analyse ${analyse.id}`}
              />
            </div>
          </CollapsibleContent>
        </Collapsible>
      </div>
      <FicheCertification
        certification={certification}
        retourFocus={boutonCertifierRef}
        repliFocus={titreRef}
      />
      <RetourSuppression value={titreRef}>
        <ConfirmationSuppression
          suppression={retrait}
          nom={(id) => id}
          texte={(id) => confirmationRetrait({ id })}
        />
      </RetourSuppression>
    </article>
  );
}

function ContenuPreuves({
  donnees,
  projet,
  certifiees,
  messages,
  onCertificationChange,
  relecture,
  onOuvrirParametres,
}: {
  donnees: PreuvesDisponibles;
  projet?: string;
  certifiees?: RequeteCertifiee[];
  messages?: MessageFil[];
  onCertificationChange?: () => void;
  relecture?: Props["relecture"];
  onOuvrirParametres?: OuvrirParametres;
}) {
  const sensVisibles = useMemo(
    () => (donnees.sens ?? []).filter((c) => c.classe !== "hypothese" && c.classe !== "consigne"),
    [donnees.sens],
  );
  const groupes = useMemo(
    () =>
      attacherCitations(
        // Spec 74 : un constat de sens `hypothese` n'est montré nulle part.
        groupesDePreuves(donnees.preuves, sensVisibles),
        donnees.citations ?? [],
        donnees.provenance.documents,
      ),
    [donnees.preuves, sensVisibles, donnees.citations, donnees.provenance.documents],
  );
  const provenanceParAnalyse = useMemo(
    () => new Map(donnees.provenance.analyses.map((a) => [a.id, a])),
    [donnees.provenance.analyses],
  );

  return (
    <div className="grid content-start gap-6 overflow-y-auto overscroll-contain p-4 *:min-w-0">
      <section aria-labelledby="titre-chiffres-preuves" className="grid gap-3">
        <h3 id="titre-chiffres-preuves" className="text-body-sm-strong text-ink">
          {sensVisibles.length > 0
            ? "Chiffres et sens par diapositive"
            : "Chiffres par diapositive"}
        </h3>
        {groupes.length === 0 ? (
          <p className="text-body-sm text-mute">
            Aucun chiffre ni constat de sens dans les textes de cette version.
          </p>
        ) : (
          <div className="grid gap-3">
            {groupes.map((groupe) => (
              <div
                key={groupe.cle}
                className="grid gap-2.5 rounded-md border border-hairline bg-canvas-soft p-3"
              >
                <h4 className="text-body-sm-strong text-ink">{libelleGroupePreuves(groupe.cle)}</h4>
                <div className="grid gap-2.5">
                  {groupe.textes.map((texte) => (
                    <div key={texte.chemin} className="grid gap-1.5">
                      <p className="text-caption text-mute" title={texte.chemin}>
                        {libelleChampPreuve(texte.champ)}
                      </p>
                      {texte.nombres.length > 0 ? (
                        <ul className="grid gap-1.5">
                          {texte.nombres.map((ligne, index) => {
                            const style = STYLES_ETAT[ligne.etat];
                            return (
                              <li
                                key={`${ligne.nombre}-${index}`}
                                className="flex flex-wrap items-baseline gap-x-2 gap-y-1 rounded-sm border border-hairline bg-canvas px-2.5 py-1.5"
                              >
                                <span className="font-mono text-code text-ink tabular-nums">
                                  {ligne.nombre}
                                </span>
                                <span
                                  className={classes(
                                    "inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-caption",
                                    style.classe,
                                  )}
                                >
                                  <IconeEtat etat={ligne.etat} />
                                  {style.libelle}
                                </span>
                                {ligne.etat === "retrouve" && ligne.detail ? (
                                  <span className="text-body-sm text-body">{ligne.detail}</span>
                                ) : null}
                                {ligne.etat === "exempte" && ligne.detail ? (
                                  <span className="text-body-sm text-mute">
                                    Raison : {ligne.detail}
                                  </span>
                                ) : null}
                                {ligne.etat === "cite" && ligne.detail ? (
                                  <span className="text-body-sm text-body">{ligne.detail}</span>
                                ) : null}
                                {ligne.etat === "cite" && ligne.citationTient === false ? (
                                  <span className="inline-flex items-center gap-1 rounded-sm bg-warning-soft px-1.5 py-0.5 text-caption text-warning-deep">
                                    <TriangleAlert aria-hidden className="size-3 shrink-0" />
                                    Ne tient plus
                                  </span>
                                ) : null}
                                {ligne.lienPassage && onOuvrirParametres ? (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      ligne.lienPassage &&
                                      onOuvrirParametres(LIENS_DIRECTS.documentLu, {
                                        document: ligne.lienPassage.document,
                                        passage: ligne.lienPassage.passage,
                                      })
                                    }
                                    aria-label={`Ouvrir le passage ${ligne.lienPassage.passage} du document ${ligne.lienPassage.document} dans Connaissances`}
                                    className={classes(
                                      "rounded-sm text-caption text-link hover:underline",
                                      focusRing,
                                    )}
                                  >
                                    Voir le document
                                  </button>
                                ) : null}
                                {ligne.etat === "absent" ? (
                                  <span className="text-body-sm text-error-deep">
                                    Absent des analyses de cette version.
                                  </span>
                                ) : null}
                              </li>
                            );
                          })}
                        </ul>
                      ) : null}
                      {texte.sens.length > 0 ? (
                        <ul aria-label="Constats de sens" className="grid gap-1.5">
                          {texte.sens.map((constat, index) => (
                            <li
                              key={`${constat.nature}-${index}`}
                              className="flex flex-wrap items-baseline gap-x-2 gap-y-1 rounded-sm border border-hairline bg-warning-soft px-2.5 py-1.5 text-warning-deep"
                            >
                              <span className="inline-flex items-center gap-1 text-caption font-medium">
                                <TriangleAlert aria-hidden className="size-3 shrink-0" />
                                {libelleNatureSens(constat.nature)}
                              </span>
                              {constat.origine === "jev" ? (
                                <span className="rounded-sm bg-canvas px-1.5 py-0.5 font-mono text-caption-mono text-body">
                                  Jev
                                </span>
                              ) : null}
                              <span className="text-body-sm">{constat.constat}</span>
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {relecture && projet ? (
        <RelectureSupport
          key={`${relecture.support}\u0000${relecture.version}`}
          projet={projet}
          support={relecture.support}
          version={relecture.version}
          etatTextes={relecture.etatTextes}
          onAllerDiapositive={relecture.onAllerDiapositive}
          onModifierTexte={relecture.onModifierTexte}
        />
      ) : null}

      <section aria-labelledby="titre-analyses-preuves" className="grid gap-3 *:min-w-0">
        <h3 id="titre-analyses-preuves" className="text-body-sm-strong text-ink">
          Analyses citées
        </h3>
        {donnees.analyses.length === 0 ? (
          <p className="text-body-sm text-mute">Aucune analyse citée.</p>
        ) : (
          <div className="grid gap-3 *:min-w-0">
            {donnees.analyses.map((analyse) => (
              <CarteAnalyse
                key={`${analyse.id}-${analyse.transformation ?? ""}`}
                analyse={analyse}
                reserves={(donnees.reserves ?? []).filter((r) => r.analyse === analyse.id)}
                eclairages={(donnees.eclairages ?? []).filter((e) => e.analyse === analyse.id)}
                provenance={provenanceParAnalyse.get(analyse.id)}
                projet={projet}
                certifiees={certifiees}
                messages={messages}
                onCertificationChange={onCertificationChange}
              />
            ))}
          </div>
        )}
      </section>

      <footer
        aria-labelledby="titre-provenance-preuves"
        className="grid gap-3 border-t border-hairline pt-4"
      >
        <h3 id="titre-provenance-preuves" className="text-body-sm-strong text-ink">
          Sources et outils
        </h3>
        {donnees.provenance.sources.length === 0 ? (
          <p className="text-body-sm text-mute">Aucune source enregistrée.</p>
        ) : (
          <ul className="grid gap-2">
            {donnees.provenance.sources.map((source) => {
              const depose = formaterDateHeure(source.depose_le);
              const dateMax = formaterDateJour(source.date_max);
              return (
                <li
                  key={source.table}
                  className="grid gap-0.5 rounded-sm border border-hairline bg-canvas-soft px-2.5 py-2 text-body-sm"
                >
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="font-mono text-caption-mono text-ink">{source.table}</span>
                    <span className="text-caption text-mute tabular-nums">
                      {source.lignes.toLocaleString("fr-FR")}{" "}
                      {source.lignes === 1 ? "ligne" : "lignes"}
                    </span>
                  </div>
                  <p className="text-caption text-body">
                    {depose ? `Déposée le ${depose}` : "Date de dépôt inconnue"}
                    {" · "}
                    {dateMax ? `Données jusqu'au ${dateMax}` : "Aucune colonne de date"}
                  </p>
                  {source.empreinte ? (
                    <p
                      className="font-mono text-caption-mono text-mute"
                      title={`Empreinte SHA-256 : ${source.empreinte}`}
                    >
                      Empreinte : {source.empreinte.slice(0, 12)}
                    </p>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
        <p className="text-caption text-mute">
          Outils : {libelleOutils(donnees.provenance.outils)}
        </p>
      </footer>
    </div>
  );
}

/** Onglet « Preuves » du panneau support (spec 29). */
export function VoletPreuves({
  lecture,
  projet,
  certifiees,
  messages,
  onCertificationChange,
  relecture,
  onOuvrirParametres,
}: Props) {
  if (lecture.etat === "chargement") {
    return (
      <p role="status" className={classes("p-4 text-body-sm text-mute", APPARAIT_TARD)}>
        Lecture des preuves
      </p>
    );
  }
  if (lecture.etat === "erreur") {
    return (
      <p role="alert" className="p-4 text-body-sm text-error-deep">
        {lecture.message}
      </p>
    );
  }
  if (estPreuvesNonDisponibles(lecture.resultat)) {
    return (
      <div className="grid content-start gap-1 p-4 text-body-sm">
        <p className="text-body-sm-strong text-ink">Preuves non disponibles pour cette version</p>
        <p className="text-mute">
          Cette version a été publiée avant l'ajout des preuves. Modifie un texte ou rejoue le
          support pour produire une version accompagnée de ses preuves.
        </p>
      </div>
    );
  }
  return (
    <ContenuPreuves
      donnees={lecture.resultat}
      projet={projet}
      certifiees={certifiees}
      messages={messages}
      onCertificationChange={onCertificationChange}
      relecture={relecture}
      onOuvrirParametres={onOuvrirParametres}
    />
  );
}
