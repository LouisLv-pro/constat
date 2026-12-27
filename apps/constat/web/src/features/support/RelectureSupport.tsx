import { useState } from "react";
import { MessageSquareText, Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import { lancerAssistant } from "@/lib/projets";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import { Markdown } from "@/features/chat/Markdown";
import { useRaisonAssistant } from "@/features/modeleDefaut/useRaisonAssistant";
import { messageRelectureIndisponible, type EtatTextes } from "./etatTextes";
import {
  BADGE_RELECTURE,
  cibleEditionRemarque,
  cleVersionRelecture,
  groupesDeRemarques,
  libelleNatureRemarque,
  libelleRejets,
  messageRelectureVide,
  notesDeRelecture,
  peutRelire,
  type RemarqueRelecture,
  type ResultatRelecture,
} from "./relecture";

// Une relecture par version, gardée en mémoire de l'interface (jamais sur disque) : elle survit
// au changement d'onglet, pas au rechargement de la page.
const memoire = new Map<string, ResultatRelecture>();

interface Props {
  projet: string;
  support: string;
  version: number;
  /** Lecture des textes de la version : seule `ok` permet la relecture (sinon le serveur refuse). */
  etatTextes: EtatTextes;
  onAllerDiapositive?: (remarque: RemarqueRelecture) => void;
  onModifierTexte?: (remarque: RemarqueRelecture) => void;
}

/** Relecture à la demande d'un support (spec 52) : un appel au modèle, rien ne s'applique seul. */
export function RelectureSupport({
  projet,
  support,
  version,
  etatTextes,
  onAllerDiapositive,
  onModifierTexte,
}: Props) {
  const cle = `${projet}\u0000${cleVersionRelecture(support, version)}`;
  const [resultat, setResultat] = useState<ResultatRelecture | null>(
    () => memoire.get(cle) ?? null,
  );
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const possible = peutRelire(etatTextes === "ok");
  const indisponible = messageRelectureIndisponible(etatTextes);
  const raisonAssistant = useRaisonAssistant("relire", projet);

  async function relire() {
    setOccupe(true);
    setErreur(null);
    try {
      const sortie = await lancerAssistant<{ remarques: RemarqueRelecture[] }>("relire", projet, {
        support,
        version,
      });
      if (sortie.etat === "propose" && sortie.proposition) {
        const suivant: ResultatRelecture = {
          etat: "propose",
          proposition: sortie.proposition,
          rejets: sortie.rejets,
        };
        memoire.set(cle, suivant);
        setResultat(suivant);
      } else if (sortie.etat === "refuse") {
        setResultat(null);
        setErreur(sortie.rejets[0] ?? "La relecture a été refusée.");
      } else {
        setResultat(null);
        setErreur("Le relecteur n'a pas rendu de remarques lisibles. Rien n'a changé.");
      }
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  const remarques = resultat?.proposition?.remarques ?? [];
  const groupes = groupesDeRemarques(remarques);
  const vide = resultat ? messageRelectureVide(remarques) : null;
  const rejets = resultat ? libelleRejets(resultat.rejets) : null;
  const notes = resultat ? notesDeRelecture(resultat.rejets) : [];

  return (
    <section aria-labelledby="titre-relecture" className="grid gap-3">
      <h3 id="titre-relecture" className="text-body-sm-strong text-ink">
        Relecture
      </h3>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe || !possible || raisonAssistant !== null}
          aria-describedby={raisonAssistant ? "raison-relire" : undefined}
          onClick={() => void relire()}
        >
          <Sparkles aria-hidden />
          {resultat ? "Relire à nouveau" : "Relire ce support"}
        </Button>
        <span className="text-caption text-mute">
          Un appel au modèle. Rien n'est modifié : les remarques sont des informations.
        </span>
      </div>
      {raisonAssistant ? (
        <p id="raison-relire" className="text-body-sm text-mute">
          {raisonAssistant}
        </p>
      ) : null}
      {indisponible ? <p className="text-body-sm text-mute">{indisponible}</p> : null}
      {occupe ? (
        <p role="status" className="text-body-sm text-mute">
          Relecture en cours
        </p>
      ) : null}
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
      {resultat && !occupe ? (
        <div className="grid gap-3">
          {vide ? (
            <p role="status" className="text-body-sm text-ink">
              {vide}
            </p>
          ) : null}
          {groupes.map((groupe) => (
            <div
              key={groupe.cle}
              className="grid gap-2 rounded-md border border-hairline bg-canvas-soft p-3"
            >
              <h4 className="text-body-sm-strong text-ink">{groupe.libelle}</h4>
              <ul aria-label={`Remarques, ${groupe.libelle}`} className="grid gap-2">
                {groupe.remarques.map((remarque, index) => {
                  const cible = cibleEditionRemarque(remarque);
                  return (
                    <li
                      key={`${remarque.chemin}-${index}`}
                      className="grid gap-1.5 rounded-sm border border-hairline bg-canvas px-2.5 py-2"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="inline-flex items-center gap-1 rounded-sm bg-canvas-soft-2 px-1.5 py-0.5 text-caption text-body">
                          <MessageSquareText aria-hidden className="size-3 shrink-0" />
                          {BADGE_RELECTURE}
                        </span>
                        <span className="text-caption text-mute">
                          {libelleNatureRemarque(remarque.nature)}
                        </span>
                        <span className="font-mono text-caption-mono text-mute">
                          {remarque.chemin}
                        </span>
                      </div>
                      <div className="text-body-sm text-ink">
                        <Markdown>{remarque.texte}</Markdown>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        {cible.diapositive !== null && onAllerDiapositive ? (
                          <button
                            type="button"
                            onClick={() => onAllerDiapositive(remarque)}
                            className={classes(
                              "rounded-sm px-1.5 py-1 text-caption text-link hover:underline",
                              focusRing,
                            )}
                          >
                            Aller à la diapositive
                          </button>
                        ) : null}
                        {onModifierTexte ? (
                          <button
                            type="button"
                            onClick={() => onModifierTexte(remarque)}
                            className={classes(
                              "rounded-sm px-1.5 py-1 text-caption text-link hover:underline",
                              focusRing,
                            )}
                          >
                            Modifier le texte
                          </button>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
          {rejets ? <p className="text-caption text-mute">{rejets}</p> : null}
          {notes.length > 0 ? (
            <ul aria-label="Limites de la relecture" className="grid gap-0.5">
              {notes.map((note, index) => (
                <li key={`${index}:${note}`} className="text-caption text-mute">
                  {note}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
