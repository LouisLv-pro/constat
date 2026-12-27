import { useEffect, useRef, useState } from "react";
import { Check, Copy } from "lucide-react";
import { Button } from "@/components/ui/button";

const AVIS = { copie: "Réponse copiée", echec: "La copie a échoué" } as const;
const DUREE_AVIS_MS = 1500;

/** Copie le texte d'une réponse (spec 107), le même que `/copier` : à côté des pouces. */
export function CopierReponse({ texte }: { texte: string }) {
  const [avis, setAvis] = useState<keyof typeof AVIS | null>(null);
  const minuteur = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(minuteur.current), []);

  function dire(suivant: keyof typeof AVIS) {
    setAvis(suivant);
    window.clearTimeout(minuteur.current);
    minuteur.current = window.setTimeout(() => setAvis(null), DUREE_AVIS_MS);
  }

  return (
    <>
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        aria-label="Copier cette réponse"
        className="text-mute"
        onClick={() =>
          void navigator.clipboard.writeText(texte).then(
            () => dire("copie"),
            () => dire("echec"),
          )
        }
      >
        {avis === "copie" ? <Check aria-hidden /> : <Copy aria-hidden />}
      </Button>
      {/* Après les pouces (`order-last`) : le texte ne les déplace pas. */}
      <span role="status" className="order-last text-caption text-mute">
        {avis ? AVIS[avis] : ""}
      </span>
    </>
  );
}
