import { useEffect, useMemo, useRef, useState } from "react";
import { Check, FilePlus2, Lock, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  exporterCas,
  lireJournal,
  type EvenementJournal,
  type LectureJournal,
  type ProjetOuvert,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { Chargement } from "./Chargement";
import {
  libelleTypeEvenement,
  PHRASE_CONFIDENTIALITE,
  resumeDetailsEvenement,
  resumeJournal,
  type LigneCompteur,
} from "./journal";
import { formaterDateHeure as formaterDateHeureCommun } from "@/lib/format";
import { VoletDecisionsJev } from "./VoletDecisionsJev";

interface Props {
  projet: ProjetOuvert;
}

type EtatLecture =
  | { etat: "chargement" }
  | { etat: "pret"; lecture: LectureJournal }
  | { etat: "erreur"; message: string };

type EtatExport =
  { etat: "en_cours" } | { etat: "ok"; chemin: string } | { etat: "erreur"; message: string };

function formaterDateHeure(iso: string): string {
  if (!iso) return "Date inconnue";
  return formaterDateHeureCommun(iso);
}

function CarteCompteurs({ titre, lignes }: { titre: string; lignes: LigneCompteur[] }) {
  return (
    <section className="grid content-start gap-2 rounded-md border border-hairline bg-canvas p-3">
      <h3 className="text-body-sm-strong text-ink">{titre}</h3>
      <dl className="grid gap-1.5 text-body-sm">
        {lignes.map((ligne) => (
          <div key={ligne.libelle} className="flex items-baseline justify-between gap-3">
            <dt className="text-body">{ligne.libelle}</dt>
            <dd className="shrink-0 font-medium text-ink tabular-nums">{ligne.valeur}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** Rubrique « Journal » des Paramètres (spec 32) : compteurs, derniers événements, cas témoin. */
export function RubriqueJournal({ projet }: Props) {
  const [etat, setEtat] = useState<EtatLecture>({ etat: "chargement" });
  const [actualisation, setActualisation] = useState(false);
  const [exports, setExports] = useState<Record<string, EtatExport>>({});
  const actif = useRef(true);

  useEffect(() => {
    actif.current = true;
    let annule = false;
    lireJournal(projet.id)
      .then((lecture) => {
        if (!annule) setEtat({ etat: "pret", lecture });
      })
      .catch((e: unknown) => {
        if (!annule) setEtat({ etat: "erreur", message: messageErreur(e) });
      });
    return () => {
      annule = true;
      actif.current = false;
    };
  }, [projet.id]);

  async function actualiser() {
    setActualisation(true);
    try {
      const lecture = await lireJournal(projet.id);
      if (actif.current) {
        setEtat({ etat: "pret", lecture });
        setExports({});
      }
    } catch (e) {
      if (actif.current) setEtat({ etat: "erreur", message: messageErreur(e) });
    } finally {
      if (actif.current) setActualisation(false);
    }
  }

  async function creerCas(cle: string, evenement: EvenementJournal) {
    setExports((precedent) => ({ ...precedent, [cle]: { etat: "en_cours" } }));
    try {
      const chemin = await exporterCas(projet.id, evenement);
      if (actif.current) {
        setExports((precedent) => ({ ...precedent, [cle]: { etat: "ok", chemin } }));
      }
    } catch (e) {
      if (actif.current) {
        setExports((precedent) => ({
          ...precedent,
          [cle]: { etat: "erreur", message: messageErreur(e) },
        }));
      }
    }
  }

  const resume = useMemo(() => (etat.etat === "pret" ? resumeJournal(etat.lecture) : null), [etat]);

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="flex items-center gap-1.5 text-body-sm text-mute">
          <Lock aria-hidden className="size-3.5 shrink-0" />
          <span>{resume?.phrase ?? PHRASE_CONFIDENTIALITE}</span>
        </p>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={etat.etat === "chargement" || actualisation}
          onClick={() => void actualiser()}
        >
          <RefreshCw
            aria-hidden
            className={actualisation ? "animate-spin motion-reduce:animate-none" : ""}
          />
          Actualiser
        </Button>
      </div>

      {etat.etat === "chargement" ? (
        <Chargement />
      ) : etat.etat === "erreur" ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {etat.message}
        </p>
      ) : resume ? (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            <CarteCompteurs titre="30 derniers jours" lignes={resume.trenteJours} />
            <CarteCompteurs titre="Depuis le début" lignes={resume.depuisLeDebut} />
          </div>

          <section aria-labelledby="titre-derniers-evenements" className="grid gap-2">
            <div className="flex items-baseline justify-between gap-2">
              <h3 id="titre-derniers-evenements" className="text-body-sm-strong text-ink">
                Derniers événements
              </h3>
              <span className="text-caption text-mute tabular-nums">
                {resume.derniers.length} {resume.derniers.length > 1 ? "événements" : "événement"}
              </span>
            </div>

            {resume.derniers.length === 0 ? (
              <p className="text-body-sm text-mute">Aucun événement enregistré pour ce projet.</p>
            ) : (
              <ul aria-label="Derniers événements du journal" className="grid gap-2">
                {resume.derniers.map((evenement, index) => {
                  const cle = `${evenement.quand}-${evenement.type}-${index}`;
                  const typeLisible = libelleTypeEvenement(evenement.type);
                  const dateLisible = formaterDateHeure(evenement.quand);
                  const detail = resumeDetailsEvenement(evenement);
                  const etatExport = exports[cle];
                  const evenementBrut: EvenementJournal = {
                    quand: evenement.quand,
                    type: evenement.type,
                    fil: evenement.fil,
                    details: evenement.details,
                  };

                  return (
                    <li
                      key={cle}
                      className="grid gap-2 rounded-md border border-hairline bg-canvas p-3"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="grid min-w-0 flex-1 gap-0.5">
                          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
                            <span className="text-body-sm-strong text-ink">{typeLisible}</span>
                            <span className="text-caption text-mute tabular-nums">
                              {dateLisible}
                            </span>
                          </div>
                          {detail ? <p className="text-body-sm text-body">{detail}</p> : null}
                        </div>
                        {evenement.cas ? (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            disabled={etatExport?.etat === "en_cours"}
                            aria-label={`En faire un cas témoin (${typeLisible}, ${dateLisible})`}
                            onClick={() => void creerCas(cle, evenementBrut)}
                          >
                            <FilePlus2 aria-hidden />
                            En faire un cas témoin
                          </Button>
                        ) : null}
                      </div>

                      {etatExport?.etat === "ok" ? (
                        <p
                          role="status"
                          className="flex flex-wrap items-center gap-1.5 rounded-sm bg-link-bg-soft px-2.5 py-1.5 text-body-sm text-link-deep"
                        >
                          <Check aria-hidden className="size-3.5 shrink-0" />
                          <span>Cas témoin enregistré :</span>
                          <span className="font-mono text-caption-mono">{etatExport.chemin}</span>
                        </p>
                      ) : null}

                      {etatExport?.etat === "erreur" ? (
                        <p
                          role="alert"
                          className="rounded-sm bg-error-soft px-2.5 py-1.5 text-body-sm text-error-deep"
                        >
                          {etatExport.message}
                        </p>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </>
      ) : null}

      <VoletDecisionsJev projetId={projet.id} />
    </div>
  );
}
