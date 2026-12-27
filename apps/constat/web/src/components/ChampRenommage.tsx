import { useState } from "react";
import { Input } from "@/components/ui/input";

interface Props {
  /** Libellé accessible du champ. */
  libelle: string;
  initial: string;
  maxLength: number;
  /**
   * Le texte saisi (Entrée), ou `null` (Échap, ou sortie du champ). `auClavier` est faux à la sortie :
   * ce qui a pris le focus le garde.
   */
  onFin: (texte: string | null, auClavier: boolean) => void;
}

/** Champ de renommage en place : Entrée valide, Échap annule, la sortie du champ annule aussi. */
export function ChampRenommage({ libelle, initial, maxLength, onFin }: Props) {
  const [valeur, setValeur] = useState(initial);
  return (
    <Input
      autoFocus
      aria-label={libelle}
      value={valeur}
      maxLength={maxLength}
      onFocus={(event) => event.currentTarget.select()}
      onChange={(event) => setValeur(event.target.value)}
      onKeyDown={(event) => {
        if (event.nativeEvent.isComposing) return;
        if (event.key === "Enter") {
          event.preventDefault();
          onFin(valeur, true);
        } else if (event.key === "Escape") {
          event.preventDefault();
          onFin(null, true);
        }
      }}
      onBlur={() => onFin(null, false)}
      className="mx-1 my-0.5 h-7 flex-1"
    />
  );
}
