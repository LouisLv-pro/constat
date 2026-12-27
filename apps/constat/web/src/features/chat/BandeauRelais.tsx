import { Button } from "@/components/ui/button";
import { constatBandeau, poursuivreDesactive, type LienFil, type MotifRelais } from "./compaction";
import type { EtatRelais } from "./useRelais";

interface Props {
  motif: MotifRelais;
  relais: EtatRelais;
  /** Un tour court : « Poursuivre » attend sa fin (le relais serait bâti sur un état partiel). */
  tourEnCours: boolean;
  /** Ce fil a déjà une suite : le bouton l'ouvre au lieu d'en créer une autre. */
  suite: LienFil | null;
  onPoursuivre: () => void;
  onOuvrirSuite: (fil: string) => void;
}

/**
 * Spec 54 : le fil devient long ou son budget approche ou est atteint. Rien n'est bloqué :
 * « Poursuivre » ouvre un fil neuf qui reprend les analyses, les supports et les dernières demandes.
 */
export function BandeauRelais({
  motif,
  relais,
  tourEnCours,
  suite,
  onPoursuivre,
  onOuvrirSuite,
}: Props) {
  const enCours = relais.etat === "prepare";
  const action = suite
    ? "Ouvrir la suite"
    : motif === "budget_atteint"
      ? "Poursuivre"
      : "Poursuivre dans une nouvelle conversation";
  return (
    <div className="grid gap-1">
      <div className="flex flex-wrap items-center gap-2 text-body-sm text-ink">
        <p>{constatBandeau(motif)}</p>
        {suite ? (
          <Button type="button" variant="outline" size="sm" onClick={() => onOuvrirSuite(suite.id)}>
            {action}
          </Button>
        ) : (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={poursuivreDesactive({ tourEnCours, relaisEnCours: enCours })}
            onClick={onPoursuivre}
          >
            {action}
          </Button>
        )}
      </div>
      {tourEnCours && !suite ? (
        <p className="text-caption text-mute">Disponible quand la réponse est terminée.</p>
      ) : null}
      {enCours ? (
        <p role="status" className="text-caption text-mute">
          Préparation du relais
        </p>
      ) : null}
      {relais.etat === "erreur" ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {relais.message}
        </p>
      ) : null}
    </div>
  );
}
