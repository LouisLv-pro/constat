import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useRetourFocus } from "@/components/useRetourFocus";
import { creerAutomatisation } from "@/lib/projets";
import { lienRubrique, messageErreur } from "@/lib/ui";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  projet: string;
  support: string;
  version: number;
  /** Titre proposé : celui du support. */
  titre: string;
  onCree: () => void;
  /** Lien direct de « Automatisation créée » vers la rubrique Automatisations (spec 13). */
  onVoirAutomatisations?: () => void;
}

export function Automatiser({
  open,
  onOpenChange,
  projet,
  support,
  version,
  titre,
  onCree,
  onVoirAutomatisations,
}: Props) {
  const [saisi, setSaisi] = useState(titre);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [cree, setCree] = useState(false);
  const retourFocus = useRetourFocus();

  async function creer() {
    setOccupe(true);
    setErreur(null);
    try {
      await creerAutomatisation(projet, support, version, saisi.trim());
      setCree(true);
      onCree();
    } catch (e) {
      setErreur(messageErreur(e));
    } finally {
      setOccupe(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md" {...retourFocus}>
        <DialogHeader>
          <DialogTitle>Automatiser ce support</DialogTitle>
          <DialogDescription>
            Quand la source est redéposée avec la même forme, « Rejouer » (Paramètres, rubrique
            Automatisations) relance les requêtes et le rendu, sans le modèle.
          </DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            void creer();
          }}
        >
          {cree ? (
            <p role="status" className="text-body-sm text-ink">
              Automatisation créée.
              {onVoirAutomatisations ? (
                <>
                  {" "}
                  <button type="button" onClick={onVoirAutomatisations} className={lienRubrique}>
                    Voir les automatisations
                  </button>
                </>
              ) : null}
            </p>
          ) : (
            <label className="grid gap-1">
              <span className="text-body-sm text-mute">Titre de l'automatisation</span>
              <Input value={saisi} onChange={(event) => setSaisi(event.target.value)} />
            </label>
          )}
          {erreur ? (
            <p role="alert" className="text-body-sm text-error-deep">
              {erreur}
            </p>
          ) : null}
          <DialogFooter>
            {cree ? (
              <Button type="button" onClick={() => onOpenChange(false)}>
                Fermer
              </Button>
            ) : (
              <Button type="submit" disabled={occupe || saisi.trim() === ""}>
                Créer
              </Button>
            )}
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
