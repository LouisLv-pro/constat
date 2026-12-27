import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { definirRegionLangsmith, verifierLangsmith } from "@/lib/langsmith";
import type { EtatLangsmith } from "@/lib/projets";
import { classes, lienRubrique, messageErreur } from "@/lib/ui";

/**
 * Spec 108 : l'état du compte LangSmith, tenu par la rubrique, qui vérifie aussi la clé juste après
 * l'avoir enregistrée. `initial` vient des réglages ; une réponse d'une route l'emporte sur lui.
 */
export function useLangsmith(initial: EtatLangsmith | undefined, clePresente: boolean) {
  const [recu, setRecu] = useState<EtatLangsmith | null>(null);
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  async function appliquer(etapes: (() => Promise<EtatLangsmith>)[]) {
    setEnCours(true);
    setErreur(null);
    try {
      for (const etape of etapes) setRecu(await etape());
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setEnCours(false);
    }
  }

  return {
    etat: recu ?? initial,
    enCours,
    erreur,
    verifier: () => appliquer([verifierLangsmith]),
    choisir: (region: string) =>
      appliquer([
        () => definirRegionLangsmith(region),
        ...(clePresente ? [verifierLangsmith] : []),
      ]),
    /** La clé a été retirée : la réponse d'avant ne vaut plus. */
    oublier: () => {
      setRecu(null);
      setErreur(null);
    },
  };
}

function phraseReponse(etat: EtatLangsmith, site: string | undefined): string | null {
  if (etat.reponse === "acceptee") return "LangSmith accepte cette clé.";
  if (etat.reponse === "refusee") {
    return `LangSmith refuse cette clé. Vérifie la région, ou crée une clé sur ${site ?? "ton serveur LangSmith"}.`;
  }
  if (etat.reponse === "injoignable") return "LangSmith ne répond pas. Réessaie plus tard.";
  return null;
}

/** Sous la clé LangSmith : la région du compte, et si LangSmith accepte la clé. */
export function RegionLangsmith({
  langsmith,
  clePresente,
}: {
  langsmith: ReturnType<typeof useLangsmith>;
  clePresente: boolean;
}) {
  const idLibelle = useId();
  const { etat, enCours, erreur } = langsmith;
  if (!etat) return null;
  const region = etat.regions.find((r) => r.id === etat.region);
  const phrase = clePresente && !enCours ? phraseReponse(etat, region?.site) : null;

  return (
    <div className="grid gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <span id={idLibelle} className="text-body-sm text-ink">
          Région du compte
        </span>
        {etat.source === "environnement" ? (
          <span className="text-body-sm text-body">
            {region?.nom ?? "adresse personnalisée"}, fixée par LANGSMITH_ENDPOINT dans
            l'environnement du serveur
          </span>
        ) : (
          <Select
            value={etat.region ?? undefined}
            disabled={enCours}
            onValueChange={(choix) => void langsmith.choisir(choix)}
          >
            <SelectTrigger size="sm" aria-labelledby={idLibelle}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {etat.regions.map((r) => (
                <SelectItem key={r.id} value={r.id}>
                  {r.nom}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
        {clePresente ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={enCours}
            onClick={() => void langsmith.verifier()}
          >
            {enCours ? "Vérification…" : "Vérifier"}
          </Button>
        ) : null}
      </div>
      {region ? (
        <p className="text-caption text-mute">
          Celle de l'adresse de ton tableau de bord :{" "}
          <a
            href={`https://${region.site}`}
            target="_blank"
            rel="noreferrer"
            className={lienRubrique}
          >
            {region.site}
          </a>
        </p>
      ) : null}
      <p
        role="status"
        className={classes(
          "text-caption empty:hidden",
          etat.reponse === "refusee" ? "text-error-deep" : "text-body",
        )}
      >
        {phrase}
      </p>
      {erreur ? (
        <p role="alert" className="text-caption text-error-deep">
          {erreur}
        </p>
      ) : null}
    </div>
  );
}
