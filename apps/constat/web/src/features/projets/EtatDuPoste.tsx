import { Button } from "@/components/ui/button";
import { classes } from "@/lib/ui";
import type { EtatDiagnostic, resumerControles } from "./accueil";
import { CopierDiagnostic } from "./CopierDiagnostic";

interface Props {
  /** `null` : vérification en cours. */
  diagnostic: EtatDiagnostic | null;
  resume: ReturnType<typeof resumerControles> | null;
  /** La carte du modèle dit déjà ce qui lui manque : ici, il ne reste que « le reste ». */
  carteModele: boolean;
  onReessayer: () => void;
}

const ETATS = { erreur: "Erreur", attention: "À voir" } as const;

/** « Ton poste », sur l'accueil (spec 45) : ce qui empêche de commencer, ou que tout est prêt. */
export function EtatDuPoste({ diagnostic, resume, carteModele, onReessayer }: Props) {
  return (
    <section aria-labelledby="titre-diagnostic" className="grid gap-2">
      <h2 id="titre-diagnostic" className="text-body-sm-strong text-ink">
        Ton poste
      </h2>
      <div role="status" className="grid gap-2 text-body-sm text-body">
        {diagnostic === null ? <p className="text-mute">Vérification en cours…</p> : null}
        {resume?.message ? (
          <p className="text-ink">{carteModele ? "Le reste est prêt" : resume.message}</p>
        ) : null}
      </div>
      {diagnostic?.statut === "injoignable" ? (
        <div role="alert" className="grid gap-2 rounded-md border border-error bg-error-soft p-3">
          <p className="text-body-sm-strong text-error-deep">{diagnostic.message}</p>
          <p className="text-body-sm text-body">{diagnostic.remede}</p>
          <div>
            <Button type="button" variant="outline" onClick={onReessayer}>
              Réessayer
            </Button>
          </div>
        </div>
      ) : null}
      {resume && resume.deplies.length > 0 ? (
        <ul className="grid divide-y divide-hairline rounded-md border border-hairline">
          {resume.deplies.map((c) => (
            <li key={c.id} className="grid gap-0.5 px-3 py-2">
              <div className="flex items-baseline justify-between gap-4">
                <span className="text-body-sm-strong text-ink">{c.libelle}</span>
                <span
                  className={classes(
                    "text-caption",
                    c.etat === "erreur" ? "text-error-deep" : "text-warning-deep",
                  )}
                >
                  {ETATS[c.etat as keyof typeof ETATS]}
                </span>
              </div>
              <p className="text-body-sm text-body">{c.detail}</p>
              {c.remede ? <p className="text-body-sm text-mute">{c.remede}</p> : null}
            </li>
          ))}
        </ul>
      ) : null}
      {resume?.resumeOk ? (
        <p className="text-body-sm text-mute">Le reste va bien : {resume.resumeOk}.</p>
      ) : null}
      {diagnostic?.statut === "ok" ? <CopierDiagnostic /> : null}
    </section>
  );
}
