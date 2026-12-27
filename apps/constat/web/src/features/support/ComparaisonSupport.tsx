import { useCallback, useEffect, useState } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Diaporama } from "@/features/visionneuse/Diaporama";
import type { LectureSupport } from "@/features/visionneuse/types";
import { comparerVersions, lireSupport, type ComparaisonVersions } from "@/lib/projets";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import {
  analysesChangees,
  cheminDeDifference,
  listerDifferences,
  type EntreeDifference,
  type EtatTexte,
} from "./comparaison";

interface Props {
  projet: string;
  support: string;
  titre: string;
  versionA: number;
  versionB: number;
  libelleA: string;
  libelleB: string;
  onFermer: () => void;
}

type EtatLecture =
  | { etat: "chargement" }
  | ({ etat: "pret" } & LectureSupport)
  | { etat: "erreur"; message: string };

type EtatDiff =
  | { etat: "chargement" }
  | { etat: "pret"; comparaison: ComparaisonVersions }
  | { etat: "refuse"; message: string };

function libelleEtat(etat: Exclude<EtatTexte, "inchange">): string {
  if (etat === "modifie") return "Modifié";
  if (etat === "ajoute") return "Ajouté";
  return "Retiré";
}

function styleEtat(etat: Exclude<EtatTexte, "inchange">): string {
  if (etat === "modifie") return "bg-warning-soft text-warning-deep";
  if (etat === "ajoute") return "bg-link-bg-soft text-link-deep";
  return "bg-error-soft text-error-deep";
}

function VueVersion({
  libelle,
  version,
  lecture,
  chemin,
  onChemin,
}: {
  libelle: string;
  version: number;
  lecture: EtatLecture;
  chemin: string | null;
  onChemin: (chemin: string) => void;
}) {
  return (
    <div className="grid h-64 min-w-0 grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)] bg-canvas @[35rem]:h-auto @[35rem]:min-h-0">
      <div className="flex items-center justify-between border-b border-hairline px-3 py-1.5 text-caption text-body">
        <span className="font-medium text-ink">{libelle}</span>
      </div>
      {lecture.etat === "pret" ? (
        <Diaporama
          support={lecture.support}
          logo={lecture.logo}
          chemin={chemin}
          onChemin={onChemin}
          pleinEcranPermis={false}
          pellicule={false}
          className="min-h-0 min-w-0 p-2"
        />
      ) : lecture.etat === "erreur" ? (
        <p role="alert" className="p-3 text-body-sm text-error-deep">
          {lecture.message}
        </p>
      ) : (
        <p role="status" className="p-3 text-body-sm text-mute">
          Lecture de la version {version}
        </p>
      )}
    </div>
  );
}

export function ComparaisonSupport({
  projet,
  support,
  titre,
  versionA,
  versionB,
  libelleA,
  libelleB,
  onFermer,
}: Props) {
  const cle = `${projet}/${support}/${versionA}/${versionB}`;
  const [lectureA, setLectureA] = useState<{ cle: string; valeur: EtatLecture } | null>(null);
  const [lectureB, setLectureB] = useState<{ cle: string; valeur: EtatLecture } | null>(null);
  const [diff, setDiff] = useState<{ cle: string; valeur: EtatDiff } | null>(null);
  // Spec 55 : un seul chemin pour les deux diaporamas. Chacun affiche la diapositive de ce
  // chemin, ou son plus proche parent quand sa version ne l'a pas : la navigation reste
  // synchronisée même quand une diapositive ajoutée décale les numéros.
  const [vue, setVue] = useState<{ cle: string; chemin: string } | null>(null);

  useEffect(() => {
    let annule = false;
    const lire = (
      version: number,
      ecrire: (valeur: { cle: string; valeur: EtatLecture }) => void,
    ) =>
      lireSupport(projet, support, version)
        .then((lu) => {
          if (!annule) ecrire({ cle, valeur: { etat: "pret", ...lu } });
        })
        .catch((e: unknown) => {
          if (!annule) ecrire({ cle, valeur: { etat: "erreur", message: messageErreur(e) } });
        });
    void lire(versionA, setLectureA);
    void lire(versionB, setLectureB);
    comparerVersions(projet, support, versionA, versionB)
      .then((comparaison) => {
        if (!annule) setDiff({ cle, valeur: { etat: "pret", comparaison } });
      })
      .catch((e: unknown) => {
        if (!annule) setDiff({ cle, valeur: { etat: "refuse", message: messageErreur(e) } });
      });
    return () => {
      annule = true;
    };
  }, [cle, projet, support, versionA, versionB]);

  const courantA: EtatLecture = lectureA?.cle === cle ? lectureA.valeur : { etat: "chargement" };
  const courantB: EtatLecture = lectureB?.cle === cle ? lectureB.valeur : { etat: "chargement" };
  const etatDiff: EtatDiff = diff?.cle === cle ? diff.valeur : { etat: "chargement" };
  const chemin = vue?.cle === cle ? vue.chemin : null;
  // Stable : les vignettes mémoïsées des deux pellicules ne se redessinent pas à chaque pas.
  const naviguer = useCallback((suivant: string) => setVue({ cle, chemin: suivant }), [cle]);

  // La diapositive est trouvée par le chemin du texte, dans la version où il existe.
  function ouvrirDifference(entree: EntreeDifference) {
    const cible = cheminDeDifference(
      entree,
      courantA.etat === "pret" ? courantA.support.diapositives : null,
      courantB.etat === "pret" ? courantB.support.diapositives : null,
    );
    if (cible !== null) naviguer(cible);
  }

  const differences = etatDiff.etat === "pret" ? listerDifferences(etatDiff.comparaison) : [];
  const analysesModifiees = etatDiff.etat === "pret" ? analysesChangees(etatDiff.comparaison) : [];

  return (
    <section
      aria-label={`Comparaison de ${libelleA} et ${libelleB} : ${titre}`}
      className="@container min-h-0 overflow-y-auto bg-canvas"
    >
      {/* Panneau étroit : tout s'empile et la section défile d'un bloc. Dès 35 rem (deux
          diapositives de 260 px au moins), les deux versions sont côte à côte. */}
      <div className="grid min-h-full grid-cols-[minmax(0,1fr)] grid-rows-[auto_auto_auto] @[35rem]:h-full @[35rem]:grid-rows-[auto_minmax(18rem,1fr)_minmax(10rem,16rem)]">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-canvas-soft px-3 py-2">
          <p className="text-body-sm-strong text-ink">
            Comparaison : {libelleA} → {libelleB}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={onFermer}>
            <X aria-hidden />
            Quitter la comparaison
          </Button>
        </div>

        <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] gap-px bg-hairline @[35rem]:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <VueVersion
            libelle={libelleA}
            version={versionA}
            lecture={courantA}
            chemin={chemin}
            onChemin={naviguer}
          />
          <VueVersion
            libelle={libelleB}
            version={versionB}
            lecture={courantB}
            chemin={chemin}
            onChemin={naviguer}
          />
        </div>

        <div
          role="region"
          aria-label="Différences entre les deux versions"
          className="grid content-start gap-3 border-t border-hairline p-3 @[35rem]:overflow-y-auto"
        >
          {etatDiff.etat === "chargement" ? (
            <p role="status" className="text-body-sm text-mute">
              Comparaison des versions en cours
            </p>
          ) : etatDiff.etat === "refuse" ? (
            <p
              role="alert"
              className="rounded-sm bg-warning-soft p-2.5 text-body-sm text-warning-deep"
            >
              {etatDiff.message}
            </p>
          ) : (
            <>
              <p className="text-caption text-mute">
                Structure : {etatDiff.comparaison.structure.sections_avant} section(s),{" "}
                {etatDiff.comparaison.structure.diapositives_avant} diapositive(s) →{" "}
                {etatDiff.comparaison.structure.sections_apres} section(s),{" "}
                {etatDiff.comparaison.structure.diapositives_apres} diapositive(s).
              </p>

              {differences.length > 0 ? (
                <div className="grid gap-1.5">
                  <h3 className="text-body-sm-strong text-ink">Textes modifiés</h3>
                  <ul className="grid gap-1">
                    {differences.map((entree) => (
                      <li key={entree.chemin}>
                        <button
                          type="button"
                          onClick={() => ouvrirDifference(entree)}
                          className={classes(
                            "grid w-full gap-1 rounded-sm border border-hairline bg-canvas p-2 text-left hover:bg-canvas-soft-2",
                            focusRing,
                          )}
                        >
                          <span className="flex flex-wrap items-center gap-2">
                            <span
                              className={classes(
                                "rounded-sm px-1.5 py-0.5 text-caption",
                                styleEtat(entree.etat),
                              )}
                            >
                              {libelleEtat(entree.etat)}
                            </span>
                            <span className="text-body-sm-strong text-ink">{entree.libelle}</span>
                            <span className="ml-auto font-mono text-caption text-mute">
                              {entree.etat === "ajoute"
                                ? `absent en v${versionA}`
                                : entree.etat === "retire"
                                  ? `absent en v${versionB}`
                                  : "voir les deux versions"}
                            </span>
                          </span>
                          <span className="text-body-sm text-body">
                            {entree.etat === "modifie" ? (
                              <>
                                « {entree.avant} » → « {entree.apres} »
                              </>
                            ) : entree.etat === "ajoute" ? (
                              <>« {entree.apres} »</>
                            ) : (
                              <>« {entree.avant} »</>
                            )}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <p className="text-body-sm text-mute">
                  Aucun texte différent entre ces deux versions.
                </p>
              )}

              {analysesModifiees.length > 0 ? (
                <div className="grid gap-1.5">
                  <h3 className="text-body-sm-strong text-ink">
                    Analyses dont les données diffèrent
                  </h3>
                  <ul className="grid gap-1 text-body-sm text-body">
                    {analysesModifiees.map((analyse) => (
                      <li
                        key={analyse.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-sm border border-hairline px-2.5 py-1.5"
                      >
                        <span className="font-mono text-caption text-ink">{analyse.id}</span>
                        <span className="text-caption text-mute">
                          {analyse.lignes_avant !== null
                            ? `${analyse.lignes_avant} lignes`
                            : "absente"}
                          {" → "}
                          {analyse.lignes_apres !== null
                            ? `${analyse.lignes_apres} lignes`
                            : "retirée"}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
