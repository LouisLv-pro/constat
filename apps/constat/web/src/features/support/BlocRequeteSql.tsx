import { useEffect, useRef, useState } from "react";
import { Check, ChevronRight, Copy } from "lucide-react";
import { LibellesAlternes } from "@/components/LibellesAlternes";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { classes, focusRing } from "@/lib/ui";
import { TexteSql } from "./TexteSql";

/** Bouton de copie du SQL enregistré (pas du texte mis en forme). */
function BoutonCopierRequete({ sql, libelle }: { sql: string; libelle: string }) {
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
          { icone: <Copy aria-hidden />, libelle },
          { icone: <Check aria-hidden />, libelle: "Copié" },
        ]}
      />
    </Button>
  );
}

interface Props {
  sql: string;
  /** Libellé du bouton de copie. */
  libelleCopie?: string;
  ouvertParDefaut?: boolean;
}

/**
 * Requête SQL d'une analyse (spec 65) : en-tête repliable avec « Copier », puis la requête mise
 * en forme (une clause par ligne, mots-clés et nombres teintés), qui revient à la ligne.
 * Sert dans la boîte de preuve d'un nombre et dans le volet Preuves d'un support.
 */
export function BlocRequeteSql({ sql, libelleCopie = "Copier", ouvertParDefaut = false }: Props) {
  return (
    <Collapsible defaultOpen={ouvertParDefaut} className="min-w-0">
      <div className="flex items-center justify-between gap-2">
        <CollapsibleTrigger
          className={classes(
            "group inline-flex items-center gap-1 rounded-sm py-1 text-body-sm-strong text-ink",
            focusRing,
          )}
        >
          <ChevronRight
            aria-hidden
            className="size-3.5 text-mute transition-transform duration-200 ease-out group-data-[state=open]:rotate-90 motion-reduce:transition-none"
          />
          Requête SQL
        </CollapsibleTrigger>
        <BoutonCopierRequete sql={sql} libelle={libelleCopie} />
      </div>
      <CollapsibleContent anime>
        <TexteSql
          sql={sql}
          className="mt-1 rounded-sm border border-hairline bg-canvas-soft p-2.5"
        />
      </CollapsibleContent>
    </Collapsible>
  );
}
