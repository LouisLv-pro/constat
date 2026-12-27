import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Check, CircleAlert, Copy, RefreshCw, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { libelleSectionTete, marqueSection } from "@/features/chat/detailTour";
import {
  lireContexte,
  type ContexteProjetLu,
  type ProjetOuvert,
  type SectionContexteProjet,
} from "@/lib/projets";
import { classes, messageErreur } from "@/lib/ui";
import { barresContexte } from "./contexteProjet";
import { Chargement } from "./Chargement";
import { avertissementColonnesNonListees } from "./projetTresLarge";

interface Props {
  projet: ProjetOuvert;
}

type EtatLecture =
  | { etat: "chargement" }
  | { etat: "pret"; lecture: ContexteProjetLu }
  | { etat: "erreur"; message: string };

function formaterNombre(valeur: number): string {
  return valeur.toLocaleString("fr-FR");
}

function BadgeEtatSection({
  nom,
  section,
  depasse,
}: {
  nom: string;
  section: SectionContexteProjet;
  depasse: boolean;
}) {
  const marque = marqueSection(section, nom);

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {marque ? (
        section.etat === "coupee" ? (
          <span className="inline-flex items-center gap-1 rounded-sm bg-error-soft px-1.5 py-0.5 text-caption text-error-deep">
            <CircleAlert aria-hidden className="size-3 shrink-0" />
            <span>{marque}</span>
          </span>
        ) : section.etat === "reduite" ? (
          <span className="inline-flex items-center gap-1 rounded-sm bg-warning-soft px-1.5 py-0.5 text-caption text-warning-deep">
            <TriangleAlert aria-hidden className="size-3 shrink-0" />
            <span>{marque}</span>
          </span>
        ) : (
          <span className="inline-flex items-center rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-mute">
            {marque}
          </span>
        )
      ) : null}
      {depasse ? (
        <span className="inline-flex items-center gap-1 rounded-sm bg-error-soft px-1.5 py-0.5 text-caption text-error-deep">
          <CircleAlert aria-hidden className="size-3 shrink-0" />
          <span>dépasse le budget</span>
        </span>
      ) : null}
    </div>
  );
}

/**
 * Rubrique « Contexte » des Paramètres (spec 41 et avertissement projet très large de la spec 36) :
 * barres par section face à son budget, avertissement des colonnes non listées, et tête du projet
 * en texte brut préformaté avec bouton « Copier ».
 */
export function RubriqueContexte({ projet }: Props) {
  const [etat, setEtat] = useState<EtatLecture>({ etat: "chargement" });
  const [actualisation, setActualisation] = useState(false);
  const [copie, setCopie] = useState(false);
  const [annonce, setAnnonce] = useState("");
  const actif = useRef(true);
  const idBarres = useId();
  const idTete = useId();

  useEffect(() => {
    actif.current = true;
    let annule = false;
    lireContexte(projet.id)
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
    setCopie(false);
    try {
      const lecture = await lireContexte(projet.id);
      if (actif.current) {
        setEtat({ etat: "pret", lecture });
        setAnnonce("Contexte du projet actualisé.");
      }
    } catch (e) {
      if (actif.current) setEtat({ etat: "erreur", message: messageErreur(e) });
    } finally {
      if (actif.current) setActualisation(false);
    }
  }

  async function copierTete(texte: string) {
    try {
      await navigator.clipboard.writeText(texte);
      if (actif.current) {
        setCopie(true);
        setAnnonce("Tête du projet copiée dans le presse-papiers.");
      }
    } catch {
      if (actif.current) setAnnonce("Impossible de copier dans le presse-papiers.");
    }
  }

  const barres = useMemo(() => {
    if (etat.etat !== "pret") return [];
    const entrees = Object.entries(etat.lecture.sections).map(([nom, section]) => ({
      nom,
      caracteres: section.caracteres,
      budget: section.budget,
    }));
    return barresContexte(entrees);
  }, [etat]);

  const avertissementLarge = useMemo(() => {
    if (etat.etat !== "pret") return null;
    const sources = etat.lecture.sections.sources;
    const nonListees = sources?.etat === "coupee" ? (sources.manquants ?? 0) : 0;
    return avertissementColonnesNonListees(nonListees);
  }, [etat]);

  const tailleTotale = etat.etat === "pret" ? etat.lecture.contexte.length : 0;
  const tokensApproches = Math.ceil(tailleTotale / 4);

  return (
    <div className="grid gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-body-sm text-mute">
          Tête du projet telle que le modèle la recevrait maintenant, section par section face à son
          budget.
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

      <span role="status" aria-live="polite" className="sr-only">
        {annonce}
      </span>

      {etat.etat === "chargement" ? (
        <Chargement />
      ) : etat.etat === "erreur" ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {etat.message}
        </p>
      ) : (
        <>
          {avertissementLarge ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-md border border-warning bg-warning-soft px-3 py-2.5 text-body-sm text-warning-deep"
            >
              <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
              <p>{avertissementLarge}</p>
            </div>
          ) : null}

          <section aria-labelledby={idBarres} className="grid gap-2.5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 id={idBarres} className="text-body-sm-strong text-ink">
                Taille par section
              </h3>
              <span className="text-caption text-mute tabular-nums">
                Total : {formaterNombre(tailleTotale)} caractères (~
                {formaterNombre(tokensApproches)} tokens)
              </span>
            </div>

            {barres.length === 0 ? (
              <p className="text-body-sm text-mute">Aucune section à afficher.</p>
            ) : (
              <ul aria-label="Sections de la tête du projet" className="grid gap-2">
                {barres.map((barre) => {
                  const section = etat.lecture.sections[barre.nom];
                  const libelle = libelleSectionTete(barre.nom);
                  const largeurPct = Math.round(barre.part * 100);
                  const couleurBarre = barre.depasse
                    ? "bg-error"
                    : section?.etat === "reduite" || section?.etat === "coupee"
                      ? "bg-warning"
                      : "bg-primary";

                  return (
                    <li
                      key={barre.nom}
                      className="grid gap-1.5 rounded-md border border-hairline bg-canvas p-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-body-sm-strong text-ink">{libelle}</span>
                          {section ? (
                            <BadgeEtatSection
                              nom={barre.nom}
                              section={section}
                              depasse={barre.depasse}
                            />
                          ) : null}
                        </div>
                        <span className="text-caption text-mute tabular-nums">
                          {formaterNombre(barre.caracteres)} / {formaterNombre(barre.budget)} car.
                        </span>
                      </div>

                      <div
                        role="progressbar"
                        aria-label={`Occupation de la section ${libelle}`}
                        aria-valuenow={barre.caracteres}
                        aria-valuemin={0}
                        aria-valuemax={barre.budget}
                        className="h-2 w-full overflow-hidden rounded-full bg-canvas-soft-2"
                      >
                        <div
                          className={classes(
                            "h-full w-full rounded-full transition-[clip-path] duration-200 ease-out motion-reduce:transition-none",
                            couleurBarre,
                          )}
                          style={{ clipPath: `inset(0 ${100 - largeurPct}% 0 0 round 9999px)` }}
                        />
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          <section aria-labelledby={idTete} className="grid gap-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 id={idTete} className="text-body-sm-strong text-ink">
                Tête du projet (texte brut)
              </h3>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => void copierTete(etat.lecture.contexte)}
              >
                {copie ? <Check aria-hidden /> : <Copy aria-hidden />}
                {copie ? "Copié" : "Copier"}
              </Button>
            </div>
            <pre className="max-h-80 overflow-auto rounded-md border border-hairline bg-canvas-soft p-3 font-mono text-code break-words whitespace-pre-wrap text-body">
              {etat.lecture.contexte}
            </pre>
          </section>
        </>
      )}
    </div>
  );
}
