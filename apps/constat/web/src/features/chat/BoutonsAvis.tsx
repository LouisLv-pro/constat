import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { ThumbsDown, ThumbsUp } from "lucide-react";
import { LibellesAlternes } from "@/components/LibellesAlternes";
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
import { classes, messageErreur } from "@/lib/ui";
import {
  creerAvis,
  erreurMotifAvis,
  MAX_MOTIF,
  type Avis,
  type AvisEnvoye,
  type SaisieAvis,
} from "./avis";

interface Props {
  /** Envoie l'avis au serveur ; une erreur rejetée s'affiche sans fermer le champ du motif. */
  onEnvoyer: (avis: AvisEnvoye) => Promise<unknown>;
  /** Complément d'accessibilité pour les boutons (ex. « cette réponse », « ce support »). */
  sujet: string;
  /** `inline` sous une réponse du fil ; `modale` dans l'en-tête compact d'un support. */
  mode?: "inline" | "modale";
  /** Avant les pouces, sur leur ligne : « Copier » d'une réponse (spec 107). */
  avant?: ReactNode;
}

/**
 * Boutons pouce haut / pouce bas (spec 32), adossés à la machine pure `creerAvis`.
 * Le pouce haut part aussitôt ; le pouce bas demande un motif (300 caractères au plus) et garde
 * le champ ouvert en cas de refus du serveur.
 */
/** Spec 67 : « Envoyer » et « Envoi... » gardent la largeur du plus long. */
function LibelleEnvoi({ enCours }: { enCours: boolean }) {
  return (
    <LibellesAlternes
      actif={enCours ? 1 : 0}
      etats={[{ libelle: "Envoyer" }, { libelle: "Envoi..." }]}
    />
  );
}

export function BoutonsAvis({ onEnvoyer, sujet, mode = "inline", avant }: Props) {
  const idChamp = useId();
  const idCompteur = useId();
  const idErreur = useId();
  const actionRef = useRef(onEnvoyer);
  useLayoutEffect(() => {
    actionRef.current = onEnvoyer;
  });
  // Machine créée une fois ; elle lit `onEnvoyer` à l'appel par `actionRef` : jamais périmé.
  const [machine] = useState<SaisieAvis>(() => creerAvis((avis) => actionRef.current(avis)));
  const boutonBasRef = useRef<HTMLButtonElement>(null);
  const champRef = useRef<HTMLTextAreaElement>(null);

  const [motifOuvert, setMotifOuvert] = useState(false);
  const [motif, setMotif] = useState("");
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [avisEnregistre, setAvisEnregistre] = useState<Avis | null>(null);

  // En mode inline, place le focus sur le champ dès l'ouverture du motif.
  useEffect(() => {
    if (mode === "inline" && motifOuvert) {
      champRef.current?.focus();
    }
  }, [mode, motifOuvert]);

  async function choisir(avis: Avis) {
    if (enCours) return;
    setErreur(null);
    if (avis === "bas") {
      if (motifOuvert) {
        annuler();
        return;
      }
      await machine.choisir("bas");
      setMotifOuvert(machine.motifOuvert());
      return;
    }
    setEnCours(true);
    try {
      await machine.choisir("haut");
      setMotifOuvert(machine.motifOuvert());
      setMotif("");
      setAvisEnregistre("haut");
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setEnCours(false);
    }
  }

  function modifierMotif(valeur: string) {
    machine.saisir(valeur);
    setMotif(valeur);
    if (erreur) setErreur(null);
  }

  function annuler() {
    if (enCours) return;
    machine.annuler();
    setMotifOuvert(machine.motifOuvert());
    setMotif("");
    setErreur(null);
    if (mode === "inline") {
      boutonBasRef.current?.focus();
    }
  }

  async function valider(event: FormEvent) {
    event.preventDefault();
    if (enCours) return;
    const probleme = erreurMotifAvis(motif);
    if (probleme) {
      setErreur(probleme);
      champRef.current?.focus();
      return;
    }
    setErreur(null);
    setEnCours(true);
    try {
      const envoye = await machine.valider();
      if (envoye) {
        setMotifOuvert(machine.motifOuvert());
        setMotif("");
        setAvisEnregistre("bas");
        if (mode === "inline") {
          boutonBasRef.current?.focus();
        }
      }
    } catch (e) {
      // Un refus du serveur s'affiche sans fermer le champ du motif.
      setErreur(messageErreur(e));
      setMotifOuvert(machine.motifOuvert());
    } finally {
      setEnCours(false);
    }
  }

  function surTouche(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Escape") {
      event.preventDefault();
      annuler();
    }
  }

  const longueur = motif.trim().length;
  const depasse = longueur > MAX_MOTIF;
  const descriptionChamp = erreur ? `${idCompteur} ${idErreur}` : idCompteur;

  const contenuFormulaire = (
    <>
      <div className="grid gap-1.5">
        <label htmlFor={idChamp} className="text-body-sm-strong text-ink">
          Qu'est-ce qui ne va pas ?
        </label>
        <Textarea
          ref={champRef}
          id={idChamp}
          value={motif}
          onChange={(event) => modifierMotif(event.target.value)}
          onKeyDown={surTouche}
          rows={3}
          placeholder="Précise ce qui pose problème (300 caractères au plus)"
          disabled={enCours}
          aria-invalid={erreur || depasse ? true : undefined}
          aria-describedby={descriptionChamp}
          className="text-body-sm"
        />
        <p
          id={idCompteur}
          className={classes(
            "text-caption tabular-nums",
            depasse ? "text-error-deep" : "text-mute",
          )}
        >
          {longueur} / {MAX_MOTIF} caractères
        </p>
      </div>
      {erreur ? (
        <p id={idErreur} role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </>
  );

  return (
    <div className={mode === "inline" ? "grid gap-2" : "inline-flex flex-wrap items-center gap-1"}>
      <div className="inline-flex flex-wrap items-center gap-1">
        {avant}
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          disabled={enCours}
          aria-label={`Avis positif sur ${sujet}`}
          aria-pressed={avisEnregistre === "haut"}
          onClick={() => void choisir("haut")}
          className={avisEnregistre === "haut" ? "bg-canvas-soft-2 text-ink" : "text-mute"}
        >
          <ThumbsUp aria-hidden />
        </Button>
        <Button
          ref={boutonBasRef}
          type="button"
          variant="ghost"
          size="icon-sm"
          disabled={enCours}
          aria-label={`Avis négatif sur ${sujet}`}
          aria-pressed={motifOuvert || avisEnregistre === "bas"}
          aria-expanded={motifOuvert}
          onClick={() => void choisir("bas")}
          className={
            motifOuvert || avisEnregistre === "bas" ? "bg-canvas-soft-2 text-ink" : "text-mute"
          }
        >
          <ThumbsDown aria-hidden />
        </Button>
        <span role="status" aria-live="polite" className="text-caption text-mute">
          {avisEnregistre ? "Avis enregistré" : ""}
        </span>
      </div>

      {!motifOuvert && erreur ? (
        <p role="alert" className="text-caption text-error-deep">
          {erreur}
        </p>
      ) : null}

      {mode === "inline" && motifOuvert ? (
        <form
          onSubmit={(event) => void valider(event)}
          className="grid gap-2.5 rounded-md border border-hairline bg-canvas-soft p-3"
        >
          {contenuFormulaire}
          <div className="flex flex-wrap items-center justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" disabled={enCours} onClick={annuler}>
              Annuler
            </Button>
            <Button type="submit" size="sm" disabled={enCours}>
              <LibelleEnvoi enCours={enCours} />
            </Button>
          </div>
        </form>
      ) : null}

      {mode === "modale" ? (
        <Dialog
          open={motifOuvert}
          onOpenChange={(ouvert) => {
            if (!ouvert && !enCours) annuler();
          }}
        >
          <DialogContent
            className="sm:max-w-md"
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              boutonBasRef.current?.focus();
            }}
          >
            <DialogHeader>
              <DialogTitle>Signaler un problème</DialogTitle>
              <DialogDescription>
                Ton avis reste dans le journal local du projet sur ce poste.
              </DialogDescription>
            </DialogHeader>
            <form onSubmit={(event) => void valider(event)} className="grid gap-3">
              {contenuFormulaire}
              <DialogFooter>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={enCours}
                  onClick={annuler}
                >
                  Annuler
                </Button>
                <Button type="submit" size="sm" disabled={enCours}>
                  <LibelleEnvoi enCours={enCours} />
                </Button>
              </DialogFooter>
            </form>
          </DialogContent>
        </Dialog>
      ) : null}
    </div>
  );
}
