import type { DateRange } from "react-day-picker";
import { fr } from "react-day-picker/locale/fr";
import { Calendar } from "@/components/ui/calendar";
import { lireJour } from "./filtres";

/** Deux dates sur un calendrier borné aux dates des données ; il s'ouvre sur la fin de la plage. */
export default function CalendrierPlage({
  bornes,
  plage,
  onPlage,
}: {
  bornes: { debut: string; fin: string };
  plage: DateRange | undefined;
  onPlage: (plage: DateRange | undefined) => void;
}) {
  const debut = lireJour(bornes.debut);
  const fin = lireJour(bornes.fin);
  return (
    <Calendar
      mode="range"
      className="mx-auto"
      locale={fr}
      // Un clic sur une plage complète en commence une autre.
      resetOnSelect
      selected={plage}
      onSelect={onPlage}
      captionLayout="dropdown"
      defaultMonth={plage?.to ?? plage?.from ?? fin}
      startMonth={debut}
      endMonth={fin}
      disabled={[...(debut ? [{ before: debut }] : []), ...(fin ? [{ after: fin }] : [])]}
    />
  );
}
