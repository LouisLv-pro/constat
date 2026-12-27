import { lienRubrique } from "@/lib/ui";
import type { DocumentCharge } from "./documentsCharges";

interface Props {
  documents: DocumentCharge[];
  /** Ouvre la rubrique Connaissances des Paramètres (spec 13). */
  onOuvrirConnaissances?: () => void;
}

/** Étape « Documents chargés » (spec 35) : titre, origine et lien vers Connaissances. */
export function DocumentsCharges({ documents, onOuvrirConnaissances }: Props) {
  if (documents.length === 0) return null;
  return (
    <div className="grid gap-0.5 text-caption text-mute">
      <p className="text-body-sm-strong text-ink">Documents chargés</p>
      <ul aria-label="Documents chargés" className="grid gap-0.5">
        {documents.map((doc) => (
          <li key={doc.id}>
            <span className="text-ink">{doc.titre}</span>
            {doc.origine ? `, ${doc.origine}` : ""}
            {doc.passages ? ` : ${doc.passages}` : ""}
          </li>
        ))}
      </ul>
      {onOuvrirConnaissances ? (
        <p>
          <button type="button" onClick={onOuvrirConnaissances} className={lienRubrique}>
            Voir dans Connaissances
          </button>
        </p>
      ) : null}
    </div>
  );
}
