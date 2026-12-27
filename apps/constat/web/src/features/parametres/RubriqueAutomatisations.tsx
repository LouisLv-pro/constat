import { useState } from "react";
import { Play, Trash2 } from "lucide-react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { ListeTextesARevoir } from "@/features/support/ListeTextesARevoir";
import {
  rejouer,
  supprimerAutomatisation,
  type Automatisation,
  type FicheSupport,
  type ProjetOuvert,
  type ResultatRejeu,
} from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { libelleExecution, nomsSources } from "./automatisations";
import { Chargement } from "./Chargement";
import { libelleTest } from "./qualite";
import { texteRequeteEnEchec } from "@/features/support/messageRejeu";

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
  /** Ouvre la nouvelle version après un rejeu réussi. */
  onOuvrirSupport?: (fiche: FicheSupport) => void;
}

interface Arret {
  automatisation: string;
  resultat: Exclude<ResultatRejeu, { etat: "publie" }>;
}

export function RubriqueAutomatisations({ projet, onChange, onOuvrirSupport }: Props) {
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [arret, setArret] = useState<Arret | null>(null);

  async function lancer(automatisation: string, corrections: Record<string, string> = {}) {
    setOccupe(true);
    setErreur(null);
    setArret(null);
    try {
      const resultat = await rejouer(projet.id, automatisation, corrections);
      await onChange();
      if (resultat.etat === "publie") onOuvrirSupport?.(resultat.fiche);
      else setArret({ automatisation, resultat });
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  async function supprimer(a: Automatisation) {
    setOccupe(true);
    setErreur(null);
    try {
      await supprimerAutomatisation(projet.id, a.id);
      setArret((courant) => (courant?.automatisation === a.id ? null : courant));
      await onChange();
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  const suppression = useSuppression<Automatisation>((a) => supprimer(a));

  const automatisations = projet.automatisations;
  return (
    <>
      <ConfirmationSuppression
        suppression={suppression}
        genre="automatisation"
        nom={(a) => a.titre}
      />
      <p className="text-body-sm text-mute">
        Une automatisation rejoue les requêtes et le rendu d'un support sur la source redéposée,
        sans appeler le modèle. Elle se crée depuis le panneau d'un support (bouton « Automatiser
        »).
      </p>
      {automatisations.length === 0 ? (
        <p className="text-body-sm text-mute">Aucune automatisation.</p>
      ) : (
        <ul className="grid gap-2">
          {automatisations.map((a) => {
            const tables = nomsSources(a.sources);
            return (
              <li
                key={a.id}
                className="flex items-center gap-3 rounded-md border border-hairline p-3"
              >
                <div className="min-w-0 flex-1">
                  <p className="truncate text-body-sm-strong text-ink">{a.titre}</p>
                  <p className="text-caption text-mute">
                    Support : {a.support}
                    {tables.length > 0 ? ` · Sources attendues : ${tables.join(", ")}` : ""}
                  </p>
                  <p className="text-caption text-mute">
                    Dernière exécution : {libelleExecution(a.derniere_execution)}
                  </p>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={occupe}
                  onClick={() => void lancer(a.id)}
                >
                  <Play aria-hidden />
                  Rejouer
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon-sm"
                  disabled={occupe}
                  aria-label={`Supprimer ${a.titre}`}
                  onClick={() => suppression.demander(a)}
                >
                  <Trash2 aria-hidden />
                </Button>
              </li>
            );
          })}
        </ul>
      )}

      {occupe ? <Chargement /> : null}
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}

      {arret?.resultat.etat === "forme_changee" ? (
        <div role="alert" className="grid gap-1 rounded-sm bg-warning-soft p-3 text-warning-deep">
          <p className="text-body-sm-strong">La forme de la source a changé, rien n'est publié.</p>
          <ul className="grid list-disc gap-1 pl-5 text-body-sm">
            {arret.resultat.ecarts.map((ecart) => (
              <li key={ecart}>{ecart}</li>
            ))}
          </ul>
        </div>
      ) : null}
      {arret?.resultat.etat === "requete_en_echec" ? (
        <p role="alert" className="rounded-sm bg-warning-soft p-3 text-body-sm text-warning-deep">
          {texteRequeteEnEchec(arret.resultat.analyse, arret.resultat.message)}
        </p>
      ) : null}
      {arret?.resultat.etat === "qualite_en_echec" ? (
        <div role="alert" className="grid gap-1 rounded-sm bg-warning-soft p-3 text-warning-deep">
          <p className="text-body-sm-strong">
            Rien n'est publié : la source « {arret.resultat.table} » a un test bloquant en échec.
          </p>
          <ul className="grid list-disc gap-1 pl-5 text-body-sm">
            {arret.resultat.tests.map((test, rang) => (
              <li key={test.id ?? rang}>{libelleTest(test)}</li>
            ))}
          </ul>
          <p className="text-body-sm">
            Corrige le fichier et redépose-le, ou relis le volet « Qualité » de cette source dans la
            rubrique Données.
          </p>
        </div>
      ) : null}
      {arret?.resultat.etat === "textes_a_revoir" ? (
        <ListeTextesARevoir
          // Une nouvelle liste de textes repart de champs préremplis.
          key={arret.resultat.textes.map((t) => t.chemin + t.texte).join("|")}
          textes={arret.resultat.textes}
          occupe={occupe}
          onRejouer={(corrections) => void lancer(arret.automatisation, corrections)}
        />
      ) : null}
    </>
  );
}
