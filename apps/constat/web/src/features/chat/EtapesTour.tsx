import { useMemo } from "react";
import type { AssembledToolCall } from "@langchain/react";
import { ChevronRight, Loader2 } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { RequeteCertifiee } from "@/lib/projets";
import { classes, focusRing } from "@/lib/ui";
import { presentationEtapeElaguee } from "./compaction";
import { annulable, type Enregistrement } from "./enregistrements";
import { Etape, intituleEtape, type IssueAnnulation } from "./Etape";
import {
  etapeDeAppel,
  organiserEtapes,
  OUTIL_TABLEAU,
  refusCorriges,
  type AffichageEtapes,
  type MessageOutil,
} from "./etapes";
import { progressionDetaillee, type AppelEnPreparation } from "./fluxTour";
import type { TableauDuFil } from "./types";

interface Props {
  appels: AssembledToolCall[];
  /** Spec 99 : appels de tout le tour ; l'agent corrige un refus dans un message suivant. */
  appelsDuTour?: readonly AssembledToolCall[];
  /** Le tour est fini : les étapes réussies se replient sous un résumé (réglage « Résumer »). */
  tourFini: boolean;
  affichage: AffichageEtapes;
  /** Un `memoriser` ou un `enregistrer` attend la décision de l'utilisateur. */
  memoireEnAttente: boolean;
  projet?: string;
  /** Spec 92 : clé `enregistrements` de l'état, par id d'appel. */
  enregistrements?: Readonly<Record<string, Enregistrement>>;
  onRetire?: () => void;
  /** Ajouts déjà annulés d'après le projet, par id d'appel : ils survivent à un rechargement. */
  annules?: readonly string[];
  onOuvrir?: (appelId: string) => void;
  /** Spec 112 : clé `tableaux_de_bord` de l'état ; sans référence, l'étape n'a rien à ouvrir. */
  tableaux?: Readonly<Record<string, TableauDuFil>>;
  /** Spec 74 : messages d'outil du fil par id d'appel (leur `artifact` porte les avertissements). */
  messagesOutil?: ReadonlyMap<string, MessageOutil>;
  /** Spec 54 : ids des résultats élagués de l'envoi au modèle (clé `elagues` de l'état). */
  elagues?: readonly string[];
  /** Spec 83 : appels dont le nom est arrivé dans le flux, avant leur exécution. */
  enPreparation?: readonly AppelEnPreparation[];
  /** Spec 30 : message de l'utilisateur de ce tour, proposé comme question à certifier. */
  question?: string;
  /** Spec 30 : requêtes certifiées du projet, pour l'insigne d'une analyse. */
  certifiees?: RequeteCertifiee[];
  /** Une certification est posée ou retirée : le projet est à relire. */
  onCertificationChange?: () => void;
}

// Clés du libellé d'une étape (`intituleEtape`), lues dès que leur valeur est écrite en entier.
const CLES_LIBELLE = ["description", "id", "titre", "note", "objet", "analyse"] as const;

/**
 * Arguments partiels lisibles : le JSON complet, sinon les valeurs déjà fermées des clés du
 * libellé (le titre d'un support s'affiche avant la fin de ses milliers de caractères).
 */
function argsLus(argsPartiels: string): Record<string, unknown> {
  try {
    const lus: unknown = JSON.parse(argsPartiels);
    return typeof lus === "object" && lus !== null && !Array.isArray(lus)
      ? (lus as Record<string, unknown>)
      : {};
  } catch {
    const lus: Record<string, unknown> = {};
    for (const cle of CLES_LIBELLE) {
      const trouve = new RegExp(`"${cle}"\\s*:\\s*"((?:[^"\\\\]|\\\\.)*)"`).exec(argsPartiels);
      if (!trouve?.[1]) continue;
      try {
        lus[cle] = JSON.parse(`"${trouve[1]}"`);
      } catch {
        // Échappement coupé ou invalide : la clé reste absente.
      }
    }
    return lus;
  }
}

// Spec 92 : ajouts annulés, par id d'appel. Tenu hors des composants pour survivre au remontage
// d'une étape (changement de conversation) ; après un rechargement, `annules` prend le relais.
const annulations = new Map<string, IssueAnnulation>();

const pluriel = (nombre: number, mot: string) => `${nombre} ${mot}${nombre > 1 ? "s" : ""}`;

/** Progression lisible de `composer_support` : sections et graphiques écrits, sinon taille écrite. */
function texteProgression(progression: {
  sections: number;
  graphiques: number;
  caracteres: number;
}): string | null {
  const parties = [
    ...(progression.sections > 0 ? [pluriel(progression.sections, "section")] : []),
    ...(progression.graphiques > 0 ? [pluriel(progression.graphiques, "graphique")] : []),
  ];
  if (parties.length > 0) return parties.join(", ");
  if (progression.caracteres === 0) return null;
  const taille =
    progression.caracteres >= 1000
      ? `${(progression.caracteres / 1000).toFixed(1).replace(".", ",")} k`
      : String(progression.caracteres);
  return `${taille} caractère${progression.caracteres > 1 ? "s" : ""} écrit${progression.caracteres > 1 ? "s" : ""}`;
}

/** Étape d'un appel encore en préparation : même gabarit que `Etape` pour prendre sa place sans saut. */
function EtapePreparation({ appel }: { appel: AppelEnPreparation }) {
  const args = argsLus(appel.argsPartiels);
  const progression =
    appel.nom === "composer_support"
      ? texteProgression(progressionDetaillee(appel.argsPartiels))
      : null;
  return (
    <li
      className={classes(
        "rounded-md border border-hairline bg-canvas-soft",
        "animate-in duration-200 ease-out fade-in motion-reduce:animate-none",
      )}
    >
      <div className="flex items-center gap-2 px-3 py-2">
        <span className="text-mute">
          <Loader2 aria-hidden className="size-4 animate-spin motion-reduce:animate-none" />
        </span>
        <span className="min-w-0 flex-1 truncate text-body-sm text-ink">
          {intituleEtape(appel.nom, args)}
        </span>
        <span className="flex shrink-0 items-center gap-2">
          {progression ? <span className="text-caption text-mute">{progression}</span> : null}
          <span className="text-caption text-mute">en préparation</span>
        </span>
      </div>
    </li>
  );
}

/** Les étapes d'un tour : une par une pendant le tour, repliées sous un résumé une fois fini. */
export function EtapesTour({
  appels,
  appelsDuTour = appels,
  tourFini,
  affichage,
  memoireEnAttente,
  projet,
  enregistrements,
  onRetire,
  annules,
  onOuvrir,
  tableaux,
  messagesOutil,
  elagues,
  enPreparation = [],
  question,
  certifiees,
  onCertificationChange,
}: Props) {
  const messages = useMemo(
    () => (question ? [{ type: "human", content: question }] : undefined),
    [question],
  );
  const parId = new Map(appels.map((a) => [a.callId, a]));
  const lues = appels.map((a) => {
    const entree = enregistrements?.[a.callId];
    return {
      ...etapeDeAppel(a, messagesOutil?.get(a.callId)),
      direct: entree !== undefined && annulable(entree),
    };
  });
  const elements = organiserEtapes(lues, { tourFini, affichage });
  const noms = new Map(appelsDuTour.map((a) => [a.callId, a.name]));
  const parLeCode = (id: string) => {
    const nom = noms.get(id);
    if (nom !== "memoriser" && nom !== "enregistrer") return true;
    // Spec 114 : un doublon n'est pas une erreur que l'agent corrige ; sa raison reste visible.
    return enregistrements?.[id]?.nature === "refus" && !enregistrements[id].proche;
  };
  const corriges = refusCorriges(
    appelsDuTour.map((a) => etapeDeAppel(a)),
    parLeCode,
  );
  const etape = (appel: AssembledToolCall) => (
    <Etape
      key={appel.callId}
      appel={appel}
      message={messagesOutil?.get(appel.callId)}
      projet={projet}
      messages={messages}
      certifiees={certifiees}
      onCertificationChange={onCertificationChange}
      enregistrement={enregistrements?.[appel.callId]}
      corrige={corriges.has(appel.callId)}
      enReprise={!tourFini && parLeCode(appel.callId)}
      issueInitiale={
        annulations.get(appel.callId) ?? (annules?.includes(appel.callId) ? "retire" : undefined)
      }
      onRetire={(issue) => {
        if (issue !== "modifie") annulations.set(appel.callId, issue);
        onRetire?.();
      }}
      enAttente={
        memoireEnAttente &&
        (appel.name === "memoriser" || appel.name === "enregistrer") &&
        enregistrements?.[appel.callId]?.carte !== false
      }
      onOuvrir={appel.name === OUTIL_TABLEAU && !tableaux?.[appel.callId] ? undefined : onOuvrir}
      mention={presentationEtapeElaguee({ id: appel.callId }, elagues).mention}
    />
  );

  return (
    <ul className="grid grid-cols-1 gap-1" aria-label="Étapes de l'agent">
      {elements.map((element) => {
        if (element.type === "etape") {
          const appel = parId.get(element.etape.id);
          return appel ? etape(appel) : null;
        }
        const cle = element.etapes.map((e) => e.id).join("+");
        return (
          <li key={cle} className="rounded-md border border-hairline bg-canvas-soft">
            <Collapsible>
              <CollapsibleTrigger
                className={classes(
                  "group flex w-full items-center gap-2 rounded-md px-3 py-2 text-left text-body-sm text-ink",
                  focusRing,
                )}
              >
                <ChevronRight
                  aria-hidden
                  className="size-4 shrink-0 text-mute transition-transform duration-200 ease-out group-data-[state=open]:rotate-90 motion-reduce:transition-none"
                />
                {element.libelle}
              </CollapsibleTrigger>
              <CollapsibleContent>
                <ul className="grid grid-cols-1 gap-1 border-t border-hairline p-2">
                  {element.etapes.map((e) => {
                    const appel = parId.get(e.id);
                    return appel ? etape(appel) : null;
                  })}
                </ul>
              </CollapsibleContent>
            </Collapsible>
          </li>
        );
      })}
      {enPreparation
        .filter((appel) => !parId.has(appel.id))
        .map((appel) => (
          // Même clé que l'étape normale : elle prend sa place sans saut quand l'outil démarre.
          <EtapePreparation key={appel.id} appel={appel} />
        ))}
    </ul>
  );
}
