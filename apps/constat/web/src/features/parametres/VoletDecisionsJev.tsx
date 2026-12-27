import { useEffect, useId, useRef, useState } from "react";
import { ChevronDown, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  lireDecisionsJev,
  type BilanDecisionJev,
  type DecisionsJevProjet,
  type EcartDecisionJev,
} from "@/lib/projets";
import { partEnPourcent } from "@/lib/format";
import { messageErreur } from "@/lib/ui";
import { DECISIONS_JEV as DECISIONS, type DescriptifDecision } from "./decisionsJev";
import { Chargement } from "./Chargement";

interface Props {
  projetId: string;
}

type EtatLecture =
  | { projetId: string; statut: "pret"; donnees: DecisionsJevProjet }
  | { projetId: string; statut: "erreur"; message: string };

function formaterPartAccords(part: number): string {
  if (!Number.isFinite(part)) return "0 %";
  return `${partEnPourcent(part)} %`;
}

function formaterProbabilite(probabilite: number | null): string {
  if (typeof probabilite !== "number" || !Number.isFinite(probabilite)) return "inconnue";
  return probabilite.toFixed(2).replace(".", ",");
}

function formaterReponse(reponse: EcartDecisionJev["reponse"]): string {
  if (typeof reponse === "boolean") return reponse ? "oui" : "non";
  if (typeof reponse === "string" && reponse.trim() !== "") return reponse;
  return "inconnue";
}

function CarteDecision({
  descriptif,
  bilan,
}: {
  descriptif: DescriptifDecision;
  bilan: BilanDecisionJev;
}) {
  const [ouvert, setOuvert] = useState(false);
  const reponses = Number.isFinite(bilan.reponses) ? Math.max(0, Math.round(bilan.reponses)) : 0;
  const ecarts = bilan.ecarts ?? [];

  return (
    <li className="grid gap-2 rounded-md border border-hairline bg-canvas p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="grid gap-0.5">
          <div className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
            <span className="text-body-sm-strong text-ink">{descriptif.libelle}</span>
            <span className="text-caption text-mute">{descriptif.portee}</span>
          </div>
          <span className="text-caption-mono text-mute">{descriptif.reglage}</span>
        </div>

        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-body-sm tabular-nums">
          <span className="text-body">
            {reponses} {reponses > 1 ? "réponses" : "réponse"}
          </span>
          {reponses > 0 ? (
            <span className="font-medium text-ink">
              {formaterPartAccords(bilan.part_accords)} d'accords
            </span>
          ) : (
            <span className="text-caption text-mute">Aucune réponse</span>
          )}
        </div>
      </div>

      {reponses > 0 && ecarts.length === 0 ? (
        <p className="text-caption text-mute">Aucun écart avec le code.</p>
      ) : null}

      {ecarts.length > 0 ? (
        <Collapsible open={ouvert} onOpenChange={setOuvert} className="grid gap-2">
          <div>
            <CollapsibleTrigger asChild>
              <Button
                type="button"
                variant="ghost"
                size="xs"
                aria-label={`${ouvert ? "Masquer" : "Afficher"} les écarts pour ${descriptif.libelle}`}
                className="-ml-2 text-body"
              >
                <ChevronDown
                  aria-hidden
                  className={
                    ouvert
                      ? "rotate-180 transition-transform motion-reduce:transition-none"
                      : "transition-transform motion-reduce:transition-none"
                  }
                />
                {ecarts.length} {ecarts.length > 1 ? "écarts" : "écart"}
              </Button>
            </CollapsibleTrigger>
          </div>

          <CollapsibleContent>
            <div className="max-h-56 overflow-auto rounded-sm border border-hairline">
              <table className="w-full text-left text-caption">
                <caption className="sr-only">Écarts de Jev pour {descriptif.libelle}</caption>
                <thead className="sticky top-0 bg-canvas-soft text-caption-mono text-mute">
                  <tr>
                    <th scope="col" className="border-b border-hairline px-2 py-1.5 font-normal">
                      Cible
                    </th>
                    <th scope="col" className="border-b border-hairline px-2 py-1.5 font-normal">
                      Réponse Jev
                    </th>
                    <th
                      scope="col"
                      className="border-b border-hairline px-2 py-1.5 text-right font-normal"
                    >
                      Probabilité
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {ecarts.map((ecart, index) => (
                    <tr
                      key={`${ecart.cible ?? "cible"}-${String(ecart.reponse)}-${index}`}
                      className="border-t border-hairline"
                    >
                      <td className="px-2 py-1 text-caption-mono text-ink">
                        {ecart.cible ?? "inconnue"}
                      </td>
                      <td className="px-2 py-1 text-body">{formaterReponse(ecart.reponse)}</td>
                      <td className="px-2 py-1 text-right text-ink tabular-nums">
                        {formaterProbabilite(ecart.probabilite)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CollapsibleContent>
        </Collapsible>
      ) : null}
    </li>
  );
}

/**
 * Volet « Jev en mode ombre » dans la rubrique Journal des Paramètres (spec 42) :
 * par décision, nombre de réponses, part d'accords avec le code et liste des écarts.
 */
export function VoletDecisionsJev({ projetId }: Props) {
  const idTitre = useId();
  const [etat, setEtat] = useState<EtatLecture | null>(null);
  const [actualisation, setActualisation] = useState(false);
  const [annonce, setAnnonce] = useState("");
  const actif = useRef(true);

  useEffect(() => {
    actif.current = true;
    let annule = false;
    lireDecisionsJev(projetId)
      .then((donnees) => {
        if (!annule) setEtat({ projetId, statut: "pret", donnees });
      })
      .catch((e: unknown) => {
        if (!annule) setEtat({ projetId, statut: "erreur", message: messageErreur(e) });
      });
    return () => {
      annule = true;
      actif.current = false;
    };
  }, [projetId]);

  const chargement = etat === null || etat.projetId !== projetId;

  async function actualiser() {
    setActualisation(true);
    try {
      const donnees = await lireDecisionsJev(projetId);
      if (actif.current) {
        setEtat({ projetId, statut: "pret", donnees });
        setAnnonce("Décisions Jev actualisées.");
      }
    } catch (e) {
      if (actif.current) {
        setEtat({ projetId, statut: "erreur", message: messageErreur(e) });
      }
    } finally {
      if (actif.current) setActualisation(false);
    }
  }

  const donnees = !chargement && etat.statut === "pret" ? etat.donnees : null;
  const totalReponses = donnees
    ? DECISIONS.reduce((somme, d) => somme + (donnees[d.cle]?.reponses ?? 0), 0)
    : 0;

  return (
    <section aria-labelledby={idTitre} className="grid gap-3 border-t border-hairline pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="grid gap-0.5">
          <h3 id={idTitre} className="text-body-sm-strong text-ink">
            Jev en mode ombre
          </h3>
          <p className="text-caption text-mute">
            Compare les réponses de Jev aux règles du code pour régler les seuils avant de passer
            une décision en actif dans la configuration.
          </p>
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          aria-label="Actualiser les décisions Jev en mode ombre"
          disabled={chargement || actualisation}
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

      {chargement ? (
        <Chargement />
      ) : etat.statut === "erreur" ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {etat.message}
        </p>
      ) : donnees ? (
        <>
          {totalReponses === 0 ? (
            <p className="text-body-sm text-mute">
              Aucune décision Jev journalisée pour ce projet. Les accords et les écarts apparaissent
              après un tour ou un dépôt avec Jev activé.
            </p>
          ) : null}
          <ul aria-label="Décisions Jev en mode ombre" className="grid gap-2">
            {DECISIONS.map((descriptif) => (
              <CarteDecision
                key={descriptif.cle}
                descriptif={descriptif}
                bilan={donnees[descriptif.cle] ?? { reponses: 0, part_accords: 0, ecarts: [] }}
              />
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}
