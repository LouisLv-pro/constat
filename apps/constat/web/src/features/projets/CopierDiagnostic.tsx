import { useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";
import { texteDiagnostic } from "@/lib/projets";

type Etat = "charge" | "pret" | "copie" | "echec";

/**
 * Copie le texte du diagnostic (sans chemin ni clé) pour un rapport de bogue (spec 45). Le texte
 * est chargé à l'affichage : le clic copie sans attendre le réseau (Safari et WebKit refusent
 * l'écriture dans le presse-papiers hors d'un geste de l'utilisateur).
 */
export function CopierDiagnostic() {
  const [texte, setTexte] = useState<string | null>(null);
  const [etat, setEtat] = useState<Etat>("charge");
  const [essai, setEssai] = useState(0);

  useEffect(() => {
    let annule = false;
    texteDiagnostic()
      .then((t) => {
        if (annule) return;
        setTexte(t);
        setEtat("pret");
      })
      .catch(() => {
        if (!annule) setEtat("echec");
      });
    return () => {
      annule = true;
    };
  }, [essai]);

  function cliquer() {
    if (texte === null) {
      setEtat("charge");
      setEssai((n) => n + 1);
      return;
    }
    navigator.clipboard.writeText(texte).then(
      () => setEtat("copie"),
      () => setEtat("echec"),
    );
  }

  const echec = etat === "echec";

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button type="button" variant="outline" disabled={etat === "charge"} onClick={cliquer}>
        {etat === "copie" ? <Check aria-hidden /> : <Copy aria-hidden />}
        {texte === null && echec ? "Réessayer" : "Copier le diagnostic"}
      </Button>
      <p
        role="status"
        className={echec ? "text-body-sm text-error-deep" : "min-h-5 text-body-sm text-mute"}
      >
        {etat === "copie" ? "Copié" : null}
        {echec
          ? texte === null
            ? "Le diagnostic n'a pas pu être préparé. Vérifie que l'agent répond."
            : "La copie a échoué. Réessaie."
          : null}
      </p>
    </div>
  );
}
