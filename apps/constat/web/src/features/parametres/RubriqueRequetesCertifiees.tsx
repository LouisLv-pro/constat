import { useState } from "react";
import { ChevronRight, RefreshCw, ShieldCheck, Trash2, TriangleAlert } from "lucide-react";
import { ConfirmationSuppression, useSuppression } from "@/components/ConfirmationSuppression";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  relancerRequetes,
  retirerCertification,
  type EtatRequeteCertifiee,
  type ProjetOuvert,
  type RequeteCertifiee,
} from "@/lib/projets";
import { classes, focusRing, messageErreur } from "@/lib/ui";
import { confirmationRetrait, raisonDeLaRequete, resumeRelance } from "./certifiees";

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
}

function formaterDate(iso: string | undefined): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString("fr-FR", { dateStyle: "medium" });
}

const ETATS: Record<EtatRequeteCertifiee, { libelle: string; classe: string }> = {
  a_jour: { libelle: "À jour", classe: "bg-link-bg-soft text-link-deep" },
  a_relancer: { libelle: "À relancer", classe: "bg-warning-soft text-warning-deep" },
  cassee: { libelle: "Cassée", classe: "bg-error-soft text-error-deep" },
};

function BadgeEtat({ etat }: { etat: EtatRequeteCertifiee }) {
  const style = ETATS[etat];
  return (
    <span
      className={classes(
        "inline-flex items-center gap-1 rounded-sm px-1.5 py-0.5 text-caption",
        style.classe,
      )}
    >
      {etat === "cassee" ? (
        <TriangleAlert aria-hidden className="size-3 shrink-0" />
      ) : etat === "a_jour" ? (
        <ShieldCheck aria-hidden className="size-3 shrink-0" />
      ) : null}
      {style.libelle}
    </span>
  );
}

export function RubriqueRequetesCertifiees({ projet, onChange }: Props) {
  const requetes = projet.certifiees ?? [];
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [statutRelance, setStatutRelance] = useState<string | null>(null);

  async function retirer(requete: RequeteCertifiee) {
    setOccupe(true);
    setErreur(null);
    setStatutRelance(null);
    try {
      await retirerCertification(projet.id, requete.id);
      await onChange();
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  async function relancer() {
    setOccupe(true);
    setErreur(null);
    setStatutRelance(null);
    try {
      const relancees = await relancerRequetes(projet.id);
      await onChange();
      setStatutRelance(resumeRelance(relancees) || "Aucune requête relancée.");
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  const suppression = useSuppression<RequeteCertifiee>((requete) => retirer(requete));

  return (
    <>
      <ConfirmationSuppression
        suppression={suppression}
        nom={(r) => r.id}
        texte={confirmationRetrait}
      />
      <p className="text-body-sm text-mute">
        Une requête certifiée devient une référence du projet : elle est relancée à chaque dépôt des
        sources qu'elle lit et proposée en exemple à l'agent quand une demande lui ressemble.
      </p>

      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe || requetes.length === 0}
          onClick={() => void relancer()}
        >
          <RefreshCw
            aria-hidden
            className={occupe ? "animate-spin motion-reduce:animate-none" : ""}
          />
          Relancer
        </Button>
        {statutRelance ? (
          <p role="status" className="text-body-sm text-ink">
            {statutRelance}
          </p>
        ) : null}
      </div>

      {requetes.length === 0 ? (
        <p className="text-body-sm text-mute">
          Aucune requête certifiée. Clique sur « Certifier » depuis une requête réussie dans une
          conversation ou dans l'onglet Preuves d'un support.
        </p>
      ) : (
        <ul aria-label="Requêtes certifiées du projet" className="grid gap-3">
          {requetes.map((requete) => {
            const etat: EtatRequeteCertifiee = requete.etat ?? "a_jour";
            const raison = raisonDeLaRequete(requete);
            const dateCertification = formaterDate(requete.certifiee_le);
            const dateRelance = formaterDate(requete.relancee_le);

            return (
              <li
                key={requete.id}
                className="grid gap-2 rounded-md border border-hairline bg-canvas p-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="grid min-w-0 gap-1">
                    <p className="text-body-sm-strong text-ink">{requete.question}</p>
                    <div className="flex flex-wrap items-center gap-2 text-caption text-mute">
                      <span className="font-mono text-caption-mono text-ink">{requete.id}</span>
                      <BadgeEtat etat={etat} />
                      {requete.tables.length > 0 ? (
                        <span>
                          {requete.tables.length === 1 ? "Table" : "Tables"} :{" "}
                          {requete.tables.join(", ")}
                        </span>
                      ) : null}
                      {dateCertification ? <span>Certifiée le {dateCertification}</span> : null}
                      {dateRelance ? <span>Relancée le {dateRelance}</span> : null}
                    </div>
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    disabled={occupe}
                    aria-label={`Retirer la certification de ${requete.id}`}
                    onClick={() => suppression.demander(requete)}
                  >
                    <Trash2 aria-hidden />
                    Retirer
                  </Button>
                </div>

                {raison ? (
                  <p className="rounded-sm bg-error-soft p-2 text-body-sm text-error-deep">
                    Requête cassée : {raison}
                  </p>
                ) : null}

                <Collapsible>
                  <CollapsibleTrigger
                    className={classes(
                      "group inline-flex items-center gap-1 rounded-sm py-0.5 text-caption text-mute hover:text-ink",
                      focusRing,
                    )}
                  >
                    <ChevronRight
                      aria-hidden
                      className="size-3.5 transition-transform group-data-[state=open]:rotate-90 motion-reduce:transition-none"
                    />
                    SQL
                  </CollapsibleTrigger>
                  <CollapsibleContent>
                    <pre className="mt-1 overflow-x-auto rounded-sm border border-hairline bg-canvas-soft p-2 font-mono text-code text-body">
                      {requete.sql}
                    </pre>
                  </CollapsibleContent>
                </Collapsible>
              </li>
            );
          })}
        </ul>
      )}

      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </>
  );
}
