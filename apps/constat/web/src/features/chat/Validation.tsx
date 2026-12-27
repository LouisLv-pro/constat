import { useEffect, useRef, useState } from "react";
import { Check, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { classes, focusRing } from "@/lib/ui";
import { champsLisibles, rubriqueDe, type Enregistrement } from "./enregistrements";

/** Une action que l'agent demande à faire valider (valeur d'interruption du HITL). */
export interface Demande {
  nom: string;
  args: Record<string, unknown>;
  description?: string;
}

export type Decision = "approve" | "reject";

export interface Validation {
  demandes: Demande[];
  /** Décisions permises pour toutes les demandes. */
  permises: Decision[];
}

function objet(valeur: unknown): Record<string, unknown> | null {
  return valeur && typeof valeur === "object" && !Array.isArray(valeur)
    ? (valeur as Record<string, unknown>)
    : null;
}

function decisionsDe(config: unknown): Decision[] {
  const brut = objet(config)?.allowed_decisions ?? objet(config)?.allowedDecisions;
  if (!Array.isArray(brut)) return ["approve", "reject"];
  return (["approve", "reject"] as const).filter((d) => brut.includes(d));
}

/**
 * Lit la valeur d'une interruption du `HumanInTheLoopMiddleware` (clés en snake_case côté
 * Python, camelCase tolérées). Renvoie null si la forme n'est pas celle d'une validation.
 */
export function lireValidation(valeur: unknown): Validation | null {
  const requete = objet(valeur);
  const brutes = requete?.action_requests ?? requete?.actionRequests;
  if (!requete || !Array.isArray(brutes) || brutes.length === 0) return null;
  const configs = requete.review_configs ?? requete.reviewConfigs;

  const demandes: Demande[] = [];
  for (const brute of brutes) {
    const demande = objet(brute);
    if (!demande || typeof demande.name !== "string") return null;
    demandes.push({
      nom: demande.name,
      args: objet(demande.args) ?? {},
      description: typeof demande.description === "string" ? demande.description : undefined,
    });
  }
  const listes = demandes.map((_, i) => decisionsDe(Array.isArray(configs) ? configs[i] : null));
  const permises = (["approve", "reject"] as const).filter((d) =>
    listes.every((liste) => liste.includes(d)),
  );
  return { demandes, permises };
}

/**
 * Nombre d'actions d'une interruption, même de forme inconnue : la reprise doit porter une
 * décision par action. Sans liste lisible : une seule.
 */
export function nombreDemandes(valeur: unknown): number {
  const requete = objet(valeur);
  const brutes = requete?.action_requests ?? requete?.actionRequests;
  return Array.isArray(brutes) && brutes.length > 0 ? brutes.length : 1;
}

function lisible(valeur: unknown): string {
  if (typeof valeur === "string") return valeur;
  if (typeof valeur === "number" || typeof valeur === "boolean") return String(valeur);
  return JSON.stringify(valeur) ?? "";
}

/** `contenu` d'un appel sans entrée d'état : objet, ou chaîne JSON comme l'agent l'accepte. */
function contenuLu(contenu: unknown): Record<string, unknown> | null {
  if (typeof contenu !== "string") return objet(contenu);
  try {
    return objet(JSON.parse(contenu));
  } catch {
    return { description: contenu };
  }
}

/** Les champs d'un enregistrement (spec 92) : avant et après, jamais de JSON. */
function Enregistree({ demande, entree }: { demande: Demande; entree?: Enregistrement }) {
  const type = entree?.objet ?? demande.args.objet;
  const champs = champsLisibles(
    type,
    entree?.avant ?? null,
    entree?.apres ?? contenuLu(demande.args.contenu),
  );
  return (
    <div className="grid gap-1">
      <p className="text-body-sm text-ink">
        {rubriqueDe(type)} :{" "}
        {entree?.nature === "modification" ? "modification proposée" : "ajout proposé"}
      </p>
      {/* Texte brut : ces valeurs viennent du modèle, elles ne sont pas interprétées. */}
      <dl className="grid gap-2 rounded-sm bg-canvas-soft-2 px-3 py-2 text-body-sm">
        {champs.map((champ) => {
          const police = champ.code ? "font-mono text-code" : "";
          return (
            <div key={champ.libelle} className="grid gap-0.5">
              <dt className="text-mute">{champ.libelle}</dt>
              {champ.avant !== null ? (
                <dd className="min-w-0 whitespace-pre-wrap break-words text-mute">
                  Avant : <span className={police}>{champ.avant}</span>
                </dd>
              ) : null}
              <dd className="min-w-0 whitespace-pre-wrap break-words text-ink">
                {champ.avant !== null ? "Après : " : null}
                <span className={police}>{champ.apres}</span>
              </dd>
            </div>
          );
        })}
      </dl>
    </div>
  );
}

function Demandee({ demande, entree }: { demande: Demande; entree?: Enregistrement }) {
  if (demande.nom === "enregistrer") return <Enregistree demande={demande} entree={entree} />;
  if (demande.nom === "memoriser") {
    const note = typeof demande.args.note === "string" ? demande.args.note : "";
    return (
      <div className="grid gap-1">
        <p className="text-body-sm text-ink">L'agent propose de retenir cette note :</p>
        {/* Texte brut : la note vient du modèle, elle n'est pas interprétée. */}
        <blockquote className="whitespace-pre-wrap break-words rounded-sm bg-canvas-soft-2 px-3 py-2 text-body-md text-ink">
          {note}
        </blockquote>
      </div>
    );
  }
  const args = Object.entries(demande.args);
  return (
    <div className="grid gap-1">
      <p className="text-body-sm text-ink">
        L'agent demande ton accord pour l'action <span className="font-medium">{demande.nom}</span>
        {demande.description ? ` : ${demande.description}` : "."}
      </p>
      {args.length > 0 ? (
        <dl className="grid gap-0.5 rounded-sm bg-canvas-soft-2 px-3 py-2 text-body-sm">
          {args.map(([cle, valeur]) => (
            <div key={cle} className="flex gap-2">
              <dt className="shrink-0 text-mute">{cle}</dt>
              <dd className="min-w-0 whitespace-pre-wrap break-words text-ink">
                {lisible(valeur)}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}

interface Props {
  validation: Validation;
  /** Spec 92 : l'entrée d'état de chaque demande, dans le même ordre. */
  enregistrements?: (Enregistrement | undefined)[];
  onDecider: (decision: Decision) => Promise<void>;
}

/** Carte de validation d'une interruption : la décision reprend le fil. */
export function CarteValidation({ validation, enregistrements, onDecider }: Props) {
  const [occupee, setOccupee] = useState(false);
  const ecriture = validation.demandes.every(
    (d) => d.nom === "memoriser" || d.nom === "enregistrer",
  );
  const carte = useRef<HTMLLIElement>(null);
  useEffect(() => {
    carte.current?.focus();
  }, []);

  async function decider(decision: Decision) {
    setOccupee(true);
    try {
      await onDecider(decision);
    } finally {
      setOccupee(false);
    }
  }

  return (
    // Spec 22 : le focus va sur la carte, pas sur « Enregistrer » : une touche Entrée n'approuve rien
    // tant qu'un bouton n'a pas le focus.
    <li
      ref={carte}
      tabIndex={-1}
      className={classes(
        "grid gap-3 rounded-md border border-hairline-strong bg-canvas-soft p-3",
        // Spec 67 : fondu et montée de 8 px en 200 ms ; le focus, lui, arrive tout de suite.
        "animate-in duration-200 ease-out fade-in-0 slide-in-from-bottom-2 motion-reduce:animate-none",
        focusRing,
      )}
    >
      {validation.demandes.map((demande, i) => (
        <Demandee key={i} demande={demande} entree={enregistrements?.[i]} />
      ))}
      <div className="flex flex-wrap gap-2">
        {validation.permises.includes("approve") ? (
          <Button type="button" disabled={occupee} onClick={() => void decider("approve")}>
            <Check aria-hidden />
            {ecriture ? "Enregistrer" : "Approuver"}
          </Button>
        ) : null}
        {validation.permises.includes("reject") ? (
          <Button
            type="button"
            variant="outline"
            disabled={occupee}
            onClick={() => void decider("reject")}
          >
            <X aria-hidden />
            {ecriture ? "Ne pas enregistrer" : "Refuser"}
          </Button>
        ) : null}
      </div>
    </li>
  );
}
