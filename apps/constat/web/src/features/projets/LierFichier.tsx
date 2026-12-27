import { useId, useState, type FormEvent } from "react";
import { Link2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { estMac } from "@/features/parametres/rubriques";
import { messageErreur } from "@/lib/ui";

/** Spec 90 : le navigateur ne donne pas le chemin d'un fichier choisi, l'utilisateur le colle. */
export function LierFichier({
  occupe,
  onLier,
}: {
  occupe: boolean;
  /** Rejette avec la raison du refus : le chemin saisi reste alors dans le champ. */
  onLier: (chemin: string) => Promise<void>;
}) {
  const [ouvert, setOuvert] = useState(false);
  const [chemin, setChemin] = useState("");
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const idAide = useId();

  function fermer() {
    setOuvert(false);
    setChemin("");
    setErreur(null);
  }

  async function soumettre(event: FormEvent) {
    event.preventDefault();
    setEnCours(true);
    setErreur(null);
    try {
      await onLier(chemin);
      fermer();
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setEnCours(false);
    }
  }

  if (!ouvert) {
    return (
      <Button
        type="button"
        variant="ghost"
        size="sm"
        disabled={occupe}
        onClick={() => setOuvert(true)}
        className="justify-self-start"
      >
        <Link2 aria-hidden />
        Lier un fichier de ce poste
      </Button>
    );
  }

  return (
    <form
      aria-label="Lier un fichier de ce poste"
      onSubmit={(event) => void soumettre(event)}
      className="grid gap-2 rounded-md border border-hairline p-3"
    >
      <Input
        value={chemin}
        onChange={(event) => setChemin(event.target.value)}
        aria-label="Chemin du fichier CSV"
        aria-describedby={idAide}
        placeholder="~/Documents/ventes.csv"
        autoFocus
        autoComplete="off"
        spellCheck={false}
      />
      <p id={idAide} className="text-caption text-mute">
        Colle le chemin d'un fichier CSV ou TSV
        {estMac() ? " (dans le Finder : ⌥⌘C sur le fichier)" : ""}. La source se met à jour quand le
        fichier change.
      </p>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={occupe || enCours || !chemin.trim()}>
          {enCours ? "Lecture en cours" : "Lier"}
        </Button>
        <Button type="button" variant="ghost" size="sm" disabled={enCours} onClick={fermer}>
          Annuler
        </Button>
      </div>
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </form>
  );
}
