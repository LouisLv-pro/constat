import { useState } from "react";
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { exporterProjet } from "@/lib/projets";
import { telechargerBlob } from "@/lib/telechargement";
import { messageErreur } from "@/lib/ui";
import { libelleExportProjet, nomFichierSur, octetsDepuisBase64 } from "./archive";

/** « Exporter le projet (OKF) » (spec 53) : archive ZIP sans les données, téléchargée en local. */
export function ExportProjet({ projet }: { projet: string }) {
  const [occupe, setOccupe] = useState(false);
  const [statut, setStatut] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);

  async function exporter() {
    setOccupe(true);
    setErreur(null);
    setStatut("");
    try {
      const sortie = await exporterProjet(projet);
      const blob = new Blob([octetsDepuisBase64(sortie.contenu_b64)], { type: "application/zip" });
      telechargerBlob(blob, nomFichierSur(sortie.nom_fichier, `${projet}-okf.zip`));
      setStatut(libelleExportProjet(sortie.fiches));
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  return (
    <section aria-labelledby="titre-export-okf" className="grid gap-2">
      <h3 id="titre-export-okf" className="text-body-sm-strong text-ink">
        Exporter le projet
      </h3>
      <p className="text-caption text-mute">
        Un bundle OKF : sources, métriques, termes, événements, requêtes certifiées et documents,
        sans les données.
      </p>
      <div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          disabled={occupe}
          onClick={() => void exporter()}
        >
          <Download aria-hidden />
          Exporter le projet (OKF)
        </Button>
      </div>
      <div role="status" aria-live="polite" className="text-caption text-mute">
        {occupe ? "Export en cours" : statut}
      </div>
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </section>
  );
}
