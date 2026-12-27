import type { Ref } from "react";
import { ChevronRight, TriangleAlert } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { classes, focusRing } from "@/lib/ui";
import { libelleGroupePreuves, libelleNatureSens } from "./preuves";
import type { AlertesVersion } from "./versions";

/**
 * Spec 74 : le bloc « Réserves » du support. Textes non vérifiés, réserves démontrées (phrase,
 * analyse, diapositive, chiffres touchés) et constats de sens démontrés ; puis les éclairages,
 * neutres et repliés. Ni hypothèse, ni consigne au modèle, ni code interne.
 */
export function ReservesSupport({
  alertes,
  nonVerifies,
  blocRef,
}: {
  alertes: AlertesVersion;
  nonVerifies: string | null;
  blocRef?: Ref<HTMLDivElement>;
}) {
  const { reserves, sens, eclairages } = alertes;
  const aDesReserves = reserves.length > 0 || sens.length > 0 || Boolean(nonVerifies);
  return (
    <>
      {aDesReserves ? (
        <div
          ref={blocRef}
          className="grid gap-1 border-b border-hairline bg-warning-soft p-3 text-warning-deep"
        >
          <p className="flex items-center gap-1 text-body-sm-strong">
            <TriangleAlert aria-hidden className="size-4" />
            Réserves
          </p>
          <ul className="grid list-disc gap-1.5 pl-5 text-body-sm">
            {nonVerifies ? <li>{nonVerifies}</li> : null}
            {reserves.map((reserve, index) => (
              <li key={`${reserve.code}-${reserve.analyse}-${index}`}>
                <p>{reserve.phrase}</p>
                <p className="text-caption">
                  Analyse {reserve.analyse}
                  {reserve.diapositives.length > 0
                    ? ` · ${reserve.diapositives
                        .map((d) => libelleGroupePreuves(d.chemin) + (d.annexe ? " (annexe)" : ""))
                        .join(", ")}`
                    : ""}
                  {reserve.chiffres.length > 0
                    ? ` · chiffres touchés : ${reserve.chiffres.join(", ")}`
                    : ""}
                </p>
                {reserve.detail ? <p className="text-caption">{reserve.detail}</p> : null}
              </li>
            ))}
            {sens.map((constat, index) => (
              <li key={`${constat.chemin}-${index}`}>
                {libelleNatureSens(constat.nature)} : {constat.constat}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {eclairages.length > 0 ? (
        <Collapsible className="border-b border-hairline bg-canvas-soft">
          <CollapsibleTrigger
            className={classes(
              "group flex w-full items-center gap-1 px-3 py-2 text-left text-caption text-mute",
              focusRing,
            )}
          >
            <ChevronRight
              aria-hidden
              className="size-3 transition-transform duration-200 ease-out group-data-[state=open]:rotate-90 motion-reduce:transition-none"
            />
            {eclairages.length === 1 ? "1 éclairage" : `${eclairages.length} éclairages`}
          </CollapsibleTrigger>
          <CollapsibleContent>
            <ul className="grid list-disc gap-1 px-3 pb-2 pl-8 text-body-sm text-body">
              {eclairages.map((eclairage, index) => (
                <li key={`${eclairage.code}-${index}`}>
                  <p>{eclairage.phrase}</p>
                  {eclairage.detail ? (
                    <p className="text-caption text-mute">{eclairage.detail}</p>
                  ) : null}
                </li>
              ))}
            </ul>
          </CollapsibleContent>
        </Collapsible>
      ) : null}
    </>
  );
}
