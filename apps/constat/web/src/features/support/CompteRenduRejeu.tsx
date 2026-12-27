import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { libelleTest } from "@/features/parametres/qualite";
import type { ResultatRejeu } from "@/lib/projets";
import { ListeTextesARevoir } from "./ListeTextesARevoir";
import { texteRequeteEnEchec } from "./messageRejeu";

export interface ArretRejeu {
  automatisation: string;
  resultat: Exclude<ResultatRejeu, { etat: "publie" }>;
}

interface Props {
  arret: ArretRejeu;
  occupe: boolean;
  /** Dans un cadre borné qui défile : l'action reste visible en pied. */
  enPied?: boolean;
  onRejouerAvecCorrections: (automatisation: string, corrections: Record<string, string>) => void;
  onFermer: () => void;
}

/** Compte rendu d'un rejeu arrêté (specs 14, 27 et 47) : forme, requête, qualité ou textes à revoir. */
export function CompteRenduRejeu({
  arret,
  occupe,
  enPied,
  onRejouerAvecCorrections,
  onFermer,
}: Props) {
  const { resultat } = arret;
  return (
    <div
      role="region"
      aria-label="Compte rendu du rejeu"
      className="grid gap-2 rounded-md border border-hairline bg-canvas p-3"
    >
      <div className="flex items-start justify-between gap-2">
        <p className="text-body-sm-strong text-ink">Compte rendu du rejeu</p>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Fermer le compte rendu du rejeu"
          onClick={onFermer}
        >
          <X aria-hidden />
        </Button>
      </div>

      {resultat.etat === "forme_changee" ? (
        <div role="alert" className="grid gap-1 rounded-sm bg-warning-soft p-2.5 text-warning-deep">
          <p className="text-body-sm-strong">La forme de la source a changé, rien n'est publié.</p>
          <ul className="grid list-disc gap-1 pl-5 text-body-sm">
            {resultat.ecarts.map((ecart) => (
              <li key={ecart}>{ecart}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {resultat.etat === "requete_en_echec" ? (
        <p role="alert" className="rounded-sm bg-warning-soft p-2.5 text-body-sm text-warning-deep">
          {texteRequeteEnEchec(resultat.analyse, resultat.message)}
        </p>
      ) : null}

      {resultat.etat === "qualite_en_echec" ? (
        <div role="alert" className="grid gap-1 rounded-sm bg-warning-soft p-2.5 text-warning-deep">
          <p className="text-body-sm-strong">
            Rien n'est publié : la source « {resultat.table} » a un test bloquant en échec.
          </p>
          <ul className="grid list-disc gap-1 pl-5 text-body-sm">
            {resultat.tests.map((test, rang) => (
              <li key={test.id ?? rang}>{libelleTest(test)}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {resultat.etat === "textes_a_revoir" ? (
        <ListeTextesARevoir
          key={resultat.textes.map((t) => t.chemin + t.texte).join("|")}
          textes={resultat.textes}
          occupe={occupe}
          enPied={enPied}
          onRejouer={(corrections) => onRejouerAvecCorrections(arret.automatisation, corrections)}
        />
      ) : null}
    </div>
  );
}
