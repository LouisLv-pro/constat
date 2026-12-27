import { useId, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { etatLocal, modifierEtatLocal } from "@/lib/etatInterface";
import { classes, focusRing } from "@/lib/ui";

interface Props {
  /** Clé de la section dans le stockage local. */
  cle: string;
  titre: string;
  /** Ouverte tant que l'utilisateur n'a pas choisi. */
  ouverteParDefaut?: boolean;
  /** Montre le contenu même repliée (recherche en cours), sans toucher à l'état choisi. */
  montrer?: boolean;
  /** Spec 69 : nombre de lignes du groupe, à côté du libellé. */
  compteur?: number;
  /** Dans l'en-tête, hors du bouton qui replie (lien « 1 archivée », spec 70). */
  entete?: ReactNode;
  children: ReactNode;
}

function lireEtat(cle: string, defaut: boolean): boolean {
  return etatLocal().sections[cle] ?? defaut;
}

function retenirEtat(cle: string, ouverte: boolean) {
  modifierEtatLocal((etat) => ({ ...etat, sections: { ...etat.sections, [cle]: ouverte } }));
}

/** Section de la barre du projet, repliable ; l'état est gardé par section. */
export function SectionRepliable({
  cle,
  titre,
  ouverteParDefaut = false,
  montrer = false,
  compteur,
  entete,
  children,
}: Props) {
  const [ouverte, setOuverte] = useState(() => lireEtat(cle, ouverteParDefaut));
  const idTitre = useId();

  return (
    <Collapsible
      asChild
      open={ouverte || montrer}
      onOpenChange={(valeur) => {
        setOuverte(valeur);
        retenirEtat(cle, valeur);
      }}
    >
      <section data-groupe="" aria-labelledby={idTitre} className="grid gap-1">
        <div className="flex items-center gap-1">
          <h2 id={idTitre} className="min-w-0 flex-1 text-caption text-mute">
            <CollapsibleTrigger
              data-titre-groupe=""
              className={classes(
                "group flex w-full items-center gap-1 rounded-sm py-1 text-left hover:bg-canvas-soft-2 hover:text-ink",
                focusRing,
              )}
            >
              <ChevronRight
                aria-hidden
                className="size-3.5 shrink-0 transition-transform duration-200 ease-out group-data-[state=open]:rotate-90 motion-reduce:transition-none"
              />
              {titre}
              {compteur !== undefined ? (
                <span className="ml-1 tabular-nums"> {compteur}</span>
              ) : null}
            </CollapsibleTrigger>
          </h2>
          {entete}
        </div>
        <CollapsibleContent anime>
          <div className="grid gap-2">{children}</div>
        </CollapsibleContent>
      </section>
    </Collapsible>
  );
}
