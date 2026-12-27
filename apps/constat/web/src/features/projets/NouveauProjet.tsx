import { useState, type FormEvent } from "react";
import { Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { messageErreur } from "@/lib/ui";
import { LONGUEUR_NOM_PROJET } from "./PanneauProjets";

interface Props {
  onCreer: (nom: string) => Promise<void>;
  /** Lance la création, après confirmation si le support ouvert a une édition à perdre. */
  avantSortieEdition?: (action: () => void) => void;
  /** Le bouton s'affiche déjà ouvert (écran d'accueil). */
  ouvert?: boolean;
}

export function NouveauProjet({
  onCreer,
  avantSortieEdition = (action) => action(),
  ouvert = false,
}: Props) {
  const [affiche, setAffiche] = useState(ouvert);
  const [nom, setNom] = useState("");
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  function annuler() {
    setAffiche(false);
    setNom("");
    setErreur(null);
  }

  function soumettre(event: FormEvent) {
    event.preventDefault();
    avantSortieEdition(() => void creer());
  }

  async function creer() {
    setOccupe(true);
    setErreur(null);
    try {
      await onCreer(nom);
      setNom("");
      setAffiche(ouvert);
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  if (!affiche) {
    return (
      <Button type="button" variant="outline" onClick={() => setAffiche(true)}>
        <Plus aria-hidden />
        Nouveau projet
      </Button>
    );
  }

  return (
    <form onSubmit={soumettre} className="grid gap-2">
      <Input
        value={nom}
        onChange={(event) => setNom(event.target.value)}
        aria-label="Nom du projet"
        placeholder="Nom du projet"
        maxLength={LONGUEUR_NOM_PROJET}
        autoFocus={!ouvert}
        autoComplete="off"
      />
      <div className="flex gap-2">
        <Button type="submit" disabled={occupe || !nom.trim()}>
          Créer le projet
        </Button>
        {ouvert ? null : (
          <Button type="button" variant="ghost" onClick={annuler}>
            Annuler
          </Button>
        )}
      </div>
      {erreur ? (
        <p role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </form>
  );
}
