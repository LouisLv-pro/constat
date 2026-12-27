import { useId, useLayoutEffect, useRef, useState, type FormEvent, type RefObject } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Textarea } from "@/components/ui/textarea";
import {
  creerCertification,
  MAX_QUESTION_CERTIFIEE,
  type Certification,
  type EtatCertification,
  type MessageFil,
} from "./certifiees";

export interface ControleurCertification extends Certification {
  /** Identifiant de l'analyse en cours de certification, ou `null` quand la fiche est fermée. */
  analyse: () => string | null;
}

interface SnapshotCertification {
  analyse: string | null;
  question: string;
  etat: EtatCertification;
}

const INITIAL: SnapshotCertification = {
  analyse: null,
  question: "",
  etat: { ouverte: false, erreur: null, enCours: false },
};

/**
 * Contrôleur React de la fiche « Certifier » (spec 30), adossé à `creerCertification`.
 * `envoyer` peut changer d'un rendu à l'autre.
 */
export function useCertification(
  envoyer: (analyse: string, question: string) => Promise<unknown>,
): ControleurCertification {
  const action = useRef(envoyer);
  useLayoutEffect(() => {
    action.current = envoyer;
  });
  const [vue, setVue] = useState<SnapshotCertification>(INITIAL);
  const analyseRef = useRef<string | null>(null);
  const instance = useRef<Certification | null>(null);

  const obtenir = () => {
    instance.current ??= creerCertification((analyse, question) =>
      action.current(analyse, question),
    );
    return instance.current;
  };

  const synchroniser = (c: Certification) => {
    const etat = c.etat();
    if (!etat.ouverte) analyseRef.current = null;
    setVue({ analyse: analyseRef.current, question: c.question(), etat });
  };

  return {
    ouvrir(analyse, messages) {
      const c = obtenir();
      analyseRef.current = analyse;
      c.ouvrir(analyse, messages);
      synchroniser(c);
    },
    question: () => vue.question,
    modifier(texte) {
      const c = obtenir();
      c.modifier(texte);
      synchroniser(c);
    },
    annuler() {
      const c = obtenir();
      c.annuler();
      synchroniser(c);
    },
    async valider() {
      const c = obtenir();
      const promesse = c.valider();
      synchroniser(c);
      await promesse;
      synchroniser(c);
    },
    etat: () => vue.etat,
    analyse: () => vue.analyse,
  };
}

interface Props {
  certification: ControleurCertification;
  /** Bouton d'origine, qui reprend le focus s'il est encore présent et actif à la fermeture. */
  retourFocus?: RefObject<HTMLElement | null>;
  /** Élément stable qui reprend le focus si le bouton d'origine a disparu après certification. */
  repliFocus?: RefObject<HTMLElement | null>;
}

/** Fiche modale « Certifier » : question préremplie et modifiable, erreur reliée au champ. */
export function FicheCertification({ certification, retourFocus, repliFocus }: Props) {
  const idChamp = useId();
  const idAide = useId();
  const idErreur = useId();
  const etat = certification.etat();
  const question = certification.question();
  const analyse = certification.analyse();
  // Garde le nom de l'analyse pendant l'animation de fermeture.
  const [analyseAffichee, setAnalyseAffichee] = useState<string | null>(analyse);
  if (analyse !== null && analyse !== analyseAffichee) setAnalyseAffichee(analyse);

  function soumettre(event: FormEvent) {
    event.preventDefault();
    void certification.valider();
  }

  return (
    <Dialog
      open={etat.ouverte}
      onOpenChange={(ouverte) => {
        if (!ouverte && !etat.enCours) certification.annuler();
      }}
    >
      <DialogContent
        className="sm:max-w-md"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          const origine = retourFocus?.current;
          const utilisable = origine?.isConnected && !origine.matches(":disabled");
          (utilisable ? origine : repliFocus?.current)?.focus();
        }}
      >
        <DialogHeader>
          <DialogTitle>Certifier cette analyse</DialogTitle>
          <DialogDescription>
            {analyseAffichee ? (
              <>
                L'analyse{" "}
                <span className="font-mono text-caption-mono text-ink">{analyseAffichee}</span> sera
                relancée à chaque dépôt de ses sources et proposée en exemple à l'agent.
              </>
            ) : (
              "L'analyse sera relancée à chaque dépôt de ses sources et proposée en exemple à l'agent."
            )}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={soumettre} className="grid gap-3">
          <div className="grid gap-1.5">
            <label htmlFor={idChamp} className="text-body-sm-strong text-ink">
              Question de référence
            </label>
            <Textarea
              id={idChamp}
              value={question}
              onChange={(event) => certification.modifier(event.target.value)}
              rows={3}
              placeholder="Ex. : Quel est le CA net par mois ?"
              disabled={etat.enCours}
              aria-invalid={etat.erreur ? true : undefined}
              aria-describedby={etat.erreur ? `${idAide} ${idErreur}` : idAide}
            />
            <p id={idAide} className="text-caption text-mute tabular-nums">
              {question.length} / {MAX_QUESTION_CERTIFIEE} caractères
            </p>
          </div>
          {etat.erreur ? (
            <p id={idErreur} role="alert" className="text-body-sm text-error-deep">
              {etat.erreur}
            </p>
          ) : null}
          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={etat.enCours}
              onClick={() => certification.annuler()}
            >
              Annuler
            </Button>
            <Button type="submit" size="sm" disabled={etat.enCours}>
              {etat.enCours ? "Certification..." : "Certifier"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export type { MessageFil };
