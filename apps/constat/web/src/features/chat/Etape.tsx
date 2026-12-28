import { memo, useEffect, useRef, useState } from "react";
import type { AssembledToolCall } from "@langchain/react";
import { Check, ChevronRight, Copy, Loader2, ShieldCheck, Table2, X } from "lucide-react";
import {
  ConfirmationSuppression,
  RetourSuppression,
  useSuppression,
} from "@/components/ConfirmationSuppression";
import { LibellesAlternes } from "@/components/LibellesAlternes";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  confirmationRetrait,
  estCertifiee,
  type MessageFil,
} from "@/features/parametres/certifiees";
import { FicheCertification, useCertification } from "@/features/parametres/FicheCertification";
import { BoutonCopierCsv, TableauAnalyse } from "@/features/support/TableauAnalyse";
import { TexteSql } from "@/features/support/TexteSql";
import { etatLocal } from "@/lib/etatInterface";
import {
  certifierRequete,
  lireAnalyse,
  retirerCertification,
  retirerEnregistrement,
  type AnalyseLue,
  type RequeteCertifiee,
} from "@/lib/projets";
import { focaliserSaisie } from "@/lib/repliFocus";
import { cn } from "@/lib/utils";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import {
  actionsEtape,
  analyseDeAppel,
  estEclairage,
  estReserve,
  etapeDeAppel,
  OUTIL_TABLEAU,
  type EtatEtape,
  type MessageOutil,
} from "./etapes";
import {
  annulable,
  intituleEnregistrement,
  rubriqueDe,
  type Enregistrement,
} from "./enregistrements";

function texte(valeur: unknown): string | undefined {
  return typeof valeur === "string" && valeur.trim() ? valeur.trim() : undefined;
}

const ETATS: Record<EtatEtape, { libelle: string; classe: string }> = {
  "en-cours": { libelle: "en cours", classe: "text-mute" },
  reussi: { libelle: "réussi", classe: "text-ink" },
  refuse: { libelle: "refusé", classe: "text-error-deep" },
};

/** Libellé habituel d'une étape (spec 83 : aussi celui d'une étape en préparation). */
export function intituleEtape(nom: string, args: Record<string, unknown>): string {
  if (nom === "interroger") {
    return `Requête : ${texte(args.description) ?? texte(args.id) ?? "en préparation"}`;
  }
  if (nom === "relire") {
    return `Analyse relue : ${texte(args.analyse) ?? "en préparation"}`;
  }
  if (nom === "afficher") {
    return `Affichage : ${texte(args.analyse) ?? "en préparation"}`;
  }
  if (nom === "composer_support") {
    return `Support : ${texte(args.titre) ?? "en préparation"}`;
  }
  if (nom === OUTIL_TABLEAU) {
    return `Tableau de bord : ${texte(args.titre) ?? "en préparation"}`;
  }
  if (nom === "memoriser") {
    return `Mémoire : ${texte(args.note) ?? "en préparation"}`;
  }
  if (nom === "enregistrer") {
    return `${rubriqueDe(args.objet)} : en préparation`;
  }
  return nom;
}

// La mémoire passe par une validation : ses états ont d'autres mots.
const ETATS_MEMOIRE: Record<EtatEtape, string> = {
  "en-cours": "en cours",
  reussi: "retenue",
  refuse: "non retenue",
};

const ETATS_ENREGISTREMENT: Record<EtatEtape, string> = {
  "en-cours": "en cours",
  reussi: "enregistré",
  refuse: "non enregistré",
};

export type IssueAnnulation = "retire" | "deja_retire" | "modifie";

/** « Annuler » d'un ajout direct (spec 92), puis ce qu'il est devenu. */
function Annulation({
  entree,
  projet,
  issueInitiale,
  onRetire,
}: {
  entree: Enregistrement;
  projet: () => string | undefined;
  issueInitiale?: IssueAnnulation;
  onRetire?: (issue: IssueAnnulation) => void;
}) {
  const [rendue, setRendue] = useState<IssueAnnulation | null>(null);
  // Le projet peut être relu après le fil : l'issue connue d'avance n'est pas figée au montage.
  const issue = rendue ?? issueInitiale ?? null;
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  async function annuler() {
    const cible = projet();
    if (!cible) {
      setErreur("Aucun projet ouvert.");
      return;
    }
    setOccupe(true);
    setErreur(null);
    try {
      const { etat } = await retirerEnregistrement(
        cible,
        entree.objet,
        entree.cle,
        entree.empreinte,
      );
      setRendue(etat);
      onRetire?.(etat);
      // Le bouton disparaît sous le focus.
      focaliserSaisie({ siLibre: true });
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-hairline px-2 py-1">
      {issue === null ? (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={occupe}
          aria-label={`Annuler : ${intituleEnregistrement(entree)}`}
          onClick={() => void annuler()}
        >
          Annuler
        </Button>
      ) : null}
      <p role="status" className="px-1 text-body-sm text-mute empty:hidden">
        {issue === "retire" ? "Annulé : élément retiré." : null}
        {issue === "deja_retire" ? "Introuvable : déjà retiré, ou modifié depuis." : null}
        {issue === "modifie"
          ? `Modifié depuis, il reste : passe par la rubrique « ${rubriqueDe(entree.objet)} » des Paramètres.`
          : null}
      </p>
      {erreur ? (
        <p role="alert" className="px-1 text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </div>
  );
}

function Icone({ etat }: { etat: EtatEtape }) {
  if (etat === "en-cours") {
    return <Loader2 aria-hidden className="size-4 animate-spin motion-reduce:animate-none" />;
  }
  return etat === "reussi" ? (
    <Check aria-hidden className="size-4" />
  ) : (
    <X aria-hidden className="size-4" />
  );
}

/** « Copier » le SQL d'une requête : le libellé passe à « Copié » un instant. */
function BoutonCopier({ sql }: { sql: string }) {
  const [copie, setCopie] = useState(false);
  const minuteur = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(minuteur.current), []);
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      onClick={() => {
        void navigator.clipboard
          .writeText(sql)
          .then(() => {
            setCopie(true);
            window.clearTimeout(minuteur.current);
            minuteur.current = window.setTimeout(() => setCopie(false), 1500);
          })
          .catch(() => undefined);
      }}
    >
      <LibellesAlternes
        actif={copie ? 1 : 0}
        etats={[
          { icone: <Copy aria-hidden />, libelle: "Copier le SQL" },
          { icone: <Check aria-hidden />, libelle: "Copié" },
        ]}
      />
    </Button>
  );
}

/** Le motif d'un refus (spec 99) : discret, il est replié d'office ; le choix fait à la main reste. */
function MotifRefus({ motif, discret }: { motif: string; discret: boolean }) {
  const [choix, setChoix] = useState<boolean | null>(null);
  return (
    <Collapsible
      open={choix ?? !discret}
      onOpenChange={setChoix}
      className="border-t border-hairline"
    >
      <CollapsibleTrigger
        // `classes`, pas `cn` : tailwind-merge prend `text-caption` pour une couleur et l'ôte.
        className={classes(
          "group flex w-full items-center gap-1 px-3 py-1 text-left text-caption text-mute",
          focusRing,
        )}
      >
        <ChevronRight
          aria-hidden
          className="size-3 transition-transform group-data-[state=open]:rotate-90 motion-reduce:transition-none"
        />
        Raison du refus
      </CollapsibleTrigger>
      <CollapsibleContent>
        <p
          className={classes(
            "px-3 pt-1 pb-2 text-body-sm wrap-break-word whitespace-pre-line",
            discret ? "text-body" : "text-error-deep",
          )}
        >
          {motif}
        </p>
      </CollapsibleContent>
    </Collapsible>
  );
}

/** Un appel d'outil, affiché comme une étape lisible. */
export const Etape = memo(function Etape({
  appel,
  message,
  projet,
  enAttente = false,
  onOuvrir,
  messages,
  certifiees,
  onCertificationChange,
  mention,
  enregistrement,
  issueInitiale,
  onRetire,
  corrige = false,
  enReprise = false,
}: {
  appel: AssembledToolCall;
  /** Refus que l'agent a corrigé plus loin dans le tour : son motif est replié. */
  corrige?: boolean;
  /** Spec 99 : refus du code pendant le tour, que l'agent peut encore corriger : motif replié. */
  enReprise?: boolean;
  /** Spec 92 : l'entrée d'état de cet appel (`memoriser` ou `enregistrer`). */
  enregistrement?: Enregistrement;
  /** Ce que « Annuler » a déjà rendu, si l'étape est remontée ou la page rechargée. */
  issueInitiale?: IssueAnnulation;
  /** Un ajout vient d'être annulé : le projet est à relire. */
  onRetire?: (issue: IssueAnnulation) => void;
  /** Spec 74 : le message d'outil du fil, dont `artifact` porte les avertissements classés. */
  message?: MessageOutil | null;
  /** Spec 54 : « non renvoyée au modèle » quand le résultat est élagué ; l'écran garde tout. */
  mention?: string | null;
  /** Identifiant du projet courant ; à défaut, le dernier projet ouvert est relu. */
  projet?: string;
  /** L'appel attend la décision de l'utilisateur (fil interrompu). */
  enAttente?: boolean;
  /** « Ouvrir » un support composé, dans sa version, ou un tableau de bord. */
  onOuvrir?: (appelId: string) => void;
  /** Messages de la conversation pour préremplir la question à la certification (spec 30). */
  messages?: MessageFil[];
  /** Requêtes certifiées connues du projet (spec 30). */
  certifiees?: RequeteCertifiee[];
  /** Appelé après certification ou retrait pour relire le projet. */
  onCertificationChange?: () => void;
}) {
  const args = (appel.args ?? {}) as Record<string, unknown>;
  const lue = etapeDeAppel(appel, message);
  const etat = lue.etat;
  const sql = appel.name === "interroger" ? texte(args.sql) : undefined;
  const analyseId = analyseDeAppel(appel);
  const actions = actionsEtape({ nom: appel.name, etat, sql });
  // Spec 74 : une réserve se montre ; un éclairage se replie ; une hypothèse n'est pas ici.
  const reserves = (lue.avertissements ?? []).filter(estReserve);
  const eclairages = (lue.avertissements ?? []).filter(estEclairage);
  // Spec 95 : dépliée, l'étape montre son intitulé en entier.
  const [sqlOuvert, setSqlOuvert] = useState(false);
  const [resultatOuvert, setResultatOuvert] = useState(false);
  const [lectureResultat, setLectureResultat] = useState<
    | { etat: "inactif" }
    | { etat: "chargement" }
    | { etat: "pret"; analyse: AnalyseLue }
    | { etat: "erreur"; message: string }
  >({ etat: "inactif" });
  const [statutLocal, setStatutLocal] = useState<boolean | null>(null);
  const [retraitEnCours, setRetraitEnCours] = useState(false);
  const [erreurCertification, setErreurCertification] = useState<string | null>(null);
  const etapeRef = useRef<HTMLLIElement>(null);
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

  function basculerResultat() {
    if (resultatOuvert) {
      setResultatOuvert(false);
      return;
    }
    setResultatOuvert(true);
    if (lectureResultat.etat === "pret" || lectureResultat.etat === "chargement") return;
    const projetCible = obtenirProjet();
    if (!projetCible || !analyseId) {
      setLectureResultat({ etat: "erreur", message: "Projet ou analyse introuvable." });
      return;
    }
    setLectureResultat({ etat: "chargement" });
    lireAnalyse(projetCible, analyseId)
      .then((analyse) => {
        if (actif.current) setLectureResultat({ etat: "pret", analyse });
      })
      .catch((e: unknown) => {
        if (actif.current) setLectureResultat({ etat: "erreur", message: messageErreur(e) });
      });
  }

  const peutVoirResultat = actions.voirResultat && Boolean(analyseId);
  const analyseCertifiee =
    statutLocal ?? (analyseId && certifiees ? estCertifiee(certifiees, analyseId) : false);
  const aActions =
    (actions.ouvrir && Boolean(onOuvrir)) ||
    (actions.copierSql && Boolean(sql)) ||
    peutVoirResultat;
  const discret = corrige || (enReprise && etat === "refuse");
  const classe = discret ? "text-mute" : ETATS[etat].classe;
  let libelle = ETATS[etat].libelle;
  const [annulationRendue, setAnnulationRendue] = useState<IssueAnnulation | null>(null);
  if (appel.name === "memoriser") {
    libelle = enAttente && etat === "en-cours" ? "en attente de validation" : ETATS_MEMOIRE[etat];
  }
  if (appel.name === "enregistrer") {
    libelle =
      enAttente && etat === "en-cours" ? "en attente de validation" : ETATS_ENREGISTREMENT[etat];
  }
  if ((annulationRendue ?? issueInitiale) === "retire") libelle = "annulé";
  if (corrige) libelle = "corrigé ensuite";

  const entete = (
    <>
      <span className={classe}>
        <Icone etat={etat} />
      </span>
      <span
        className={classes(
          "min-w-0 flex-1 text-body-sm text-ink",
          sqlOuvert ? "wrap-break-word" : "truncate",
        )}
      >
        {enregistrement ? intituleEnregistrement(enregistrement) : intituleEtape(appel.name, args)}
      </span>
      <span className={classes("text-caption", classe)}>{libelle}</span>
    </>
  );

  return (
    <li
      ref={etapeRef}
      tabIndex={-1}
      className={classes("rounded-md border border-hairline bg-canvas-soft", focusRing)}
    >
      {sql ? (
        <Collapsible open={sqlOuvert} onOpenChange={setSqlOuvert}>
          <CollapsibleTrigger
            className={cn(
              "group flex w-full items-center gap-2 rounded-md px-3 py-2 text-left",
              focusRing,
            )}
          >
            {entete}
            <span className="flex items-center gap-1 text-caption text-mute">
              SQL
              <ChevronRight
                aria-hidden
                className="size-3 transition-transform group-data-[state=open]:rotate-90 motion-reduce:transition-none"
              />
            </span>
          </CollapsibleTrigger>
          <CollapsibleContent>
            <TexteSql sql={sql} imbrique className="border-t border-hairline px-3 py-2" />
          </CollapsibleContent>
        </Collapsible>
      ) : (
        <div className="flex items-center gap-2 px-3 py-2">{entete}</div>
      )}
      {mention ? (
        <p className="border-t border-hairline px-3 py-1 text-caption text-mute">
          Étape {mention} : son analyse reste lisible par « Voir le résultat ».
        </p>
      ) : null}
      {lue.motif ? <MotifRefus motif={lue.motif} discret={discret} /> : null}
      {reserves.length > 0 ? (
        <div className="border-t border-hairline px-3 py-2 text-body-sm text-ink">
          <p className="text-body-sm-strong">À vérifier</p>
          <ul className="list-disc pl-5">
            {reserves.map((reserve, rang) => (
              <li key={`${reserve.code}-${rang}`}>
                <p>{reserve.phrase}</p>
                {reserve.detail ? <p className="text-mute">{reserve.detail}</p> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {eclairages.length > 0 ? (
        <Collapsible className="border-t border-hairline">
          <CollapsibleTrigger
            className={cn(
              "group flex w-full items-center gap-1 px-3 py-1 text-left text-caption text-mute",
              focusRing,
            )}
          >
            <ChevronRight
              aria-hidden
              className="size-3 transition-transform group-data-[state=open]:rotate-90 motion-reduce:transition-none"
            />
            {eclairages.length === 1 ? "1 éclairage" : `${eclairages.length} éclairages`}
          </CollapsibleTrigger>
          <CollapsibleContent>
            <ul className="list-disc px-3 py-1 pl-8 text-body-sm text-body">
              {eclairages.map((eclairage, rang) => (
                <li key={`${eclairage.code}-${rang}`}>
                  <p>{eclairage.phrase}</p>
                  {eclairage.detail ? <p className="text-mute">{eclairage.detail}</p> : null}
                </li>
              ))}
            </ul>
          </CollapsibleContent>
        </Collapsible>
      ) : null}
      {enregistrement && etat === "reussi" && annulable(enregistrement) ? (
        <Annulation
          entree={enregistrement}
          projet={obtenirProjet}
          issueInitiale={issueInitiale}
          onRetire={(rendu) => {
            setAnnulationRendue(rendu);
            onRetire?.(rendu);
          }}
        />
      ) : null}
      {aActions ? (
        <div className="flex flex-wrap items-center gap-1 border-t border-hairline px-2 py-1">
          {actions.ouvrir && onOuvrir ? (
            <Button type="button" variant="ghost" size="sm" onClick={() => onOuvrir(appel.callId)}>
              Ouvrir
            </Button>
          ) : null}
          {actions.copierSql && sql ? <BoutonCopier sql={sql} /> : null}
          {peutVoirResultat ? (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              aria-expanded={resultatOuvert}
              onClick={basculerResultat}
            >
              <Table2 aria-hidden />
              {resultatOuvert ? "Masquer le résultat" : "Voir le résultat"}
            </Button>
          ) : null}
          {resultatOuvert && lectureResultat.etat === "pret" ? (
            <BoutonCopierCsv
              lignes={lectureResultat.analyse.lignes}
              colonnes={lectureResultat.analyse.colonnes}
            />
          ) : null}
          {peutVoirResultat && analyseId ? (
            analyseCertifiee ? (
              <>
                <span className="inline-flex items-center gap-1 rounded-sm bg-link-bg-soft px-2 py-0.5 text-caption text-link-deep">
                  <ShieldCheck aria-hidden className="size-3 shrink-0" />
                  Certifiée
                </span>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  disabled={retraitEnCours}
                  aria-label={`Retirer la certification de ${analyseId}`}
                  onClick={() => retrait.demander(analyseId)}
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
                aria-label={`Certifier l'analyse ${analyseId}`}
                onClick={() => {
                  setErreurCertification(null);
                  certification.ouvrir(analyseId, messages ?? []);
                }}
              >
                <ShieldCheck aria-hidden />
                Certifier
              </Button>
            )
          ) : null}
        </div>
      ) : null}
      {erreurCertification ? (
        <p role="alert" className="border-t border-hairline px-3 py-2 text-body-sm text-error-deep">
          {erreurCertification}
        </p>
      ) : null}
      {resultatOuvert ? (
        <div className="border-t border-hairline px-3 py-2">
          {lectureResultat.etat === "chargement" ? (
            <p role="status" className="text-body-sm text-mute">
              Lecture du résultat
            </p>
          ) : lectureResultat.etat === "erreur" ? (
            <p role="alert" className="text-body-sm text-error-deep">
              {lectureResultat.message}
            </p>
          ) : lectureResultat.etat === "pret" ? (
            <TableauAnalyse
              lignes={lectureResultat.analyse.lignes}
              colonnes={lectureResultat.analyse.colonnes}
              legende={`Résultat de l'analyse ${lectureResultat.analyse.id}`}
              avecCopie={false}
              replie={false}
            />
          ) : null}
        </div>
      ) : null}
      {peutVoirResultat ? (
        <>
          <FicheCertification
            certification={certification}
            retourFocus={boutonCertifierRef}
            repliFocus={etapeRef}
          />
          <RetourSuppression value={etapeRef}>
            <ConfirmationSuppression
              suppression={retrait}
              nom={(id) => id}
              texte={(id) => confirmationRetrait({ id })}
            />
          </RetourSuppression>
        </>
      ) : null}
    </li>
  );
});
