import { useRef, useState, type ClipboardEvent, type RefObject } from "react";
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
import { ajouterSource } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { creerControleurCollage, detecterCollageTabulaire, type CollageEnAttente } from "./collage";

/**
 * Spec 49, collage tabulaire : intercepte seulement un long collage en forme de tableau. Le reste
 * suit le collage natif du navigateur (annulation comprise). Le texte collé n'est jamais interprété.
 */
export function useCollage({
  projet,
  champ,
  valeur,
  surChangement,
  surSource,
}: {
  projet: string | undefined;
  champ: RefObject<HTMLTextAreaElement | null>;
  valeur: string;
  surChangement: (valeur: string) => void;
  /** Source enregistrée : le parent l'annonce. */
  surSource?: (nomFichier: string) => void;
}) {
  const [collage, setCollage] = useState<CollageEnAttente | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  // Place du curseur après « Coller quand même », rendue avec le focus quand la boîte est fermée.
  const curseur = useRef<number | null>(null);

  // Un contrôleur par action, sur le collage en attente : ses rappels voient l'état courant.
  function controleur() {
    const c = creerControleurCollage({
      inserer: (texte) => {
        const zone = champ.current;
        const debut = zone?.selectionStart ?? valeur.length;
        const fin = zone?.selectionEnd ?? debut;
        surChangement(valeur.slice(0, debut) + texte + valeur.slice(fin));
        curseur.current = debut + texte.length;
      },
      enregistrerSource: async (nomFichier, csv) => {
        if (!projet) throw new Error("Aucun projet ouvert.");
        await ajouterSource(projet, new File([csv], nomFichier, { type: "text/csv" }));
        surSource?.(nomFichier);
      },
    });
    if (collage) c.coller(collage.texte);
    return c;
  }

  function fermer() {
    setCollage(null);
    setErreur(null);
  }

  return {
    surColler(event: ClipboardEvent<HTMLTextAreaElement>) {
      const texte = event.clipboardData.getData("text/plain");
      const detection = detecterCollageTabulaire(texte);
      if (!projet || !detection) return;
      event.preventDefault();
      setErreur(null);
      setCollage({ texte, ...detection });
    },
    collage,
    occupe,
    erreur,
    collerQuandMeme() {
      controleur().collerQuandMeme();
      fermer();
    },
    annuler: fermer,
    rendreFocus() {
      champ.current?.focus();
      if (curseur.current !== null) {
        champ.current?.setSelectionRange(curseur.current, curseur.current);
      }
      curseur.current = null;
    },
    async enregistrer(nom: string) {
      setOccupe(true);
      setErreur(null);
      try {
        if (await controleur().enregistrerCommeSource(nom)) fermer();
      } catch (e) {
        setErreur(messageErreur(e));
      } finally {
        setOccupe(false);
      }
    },
  };
}

export function BoiteCollage({
  collage,
  occupe,
  erreur,
  onQuandMeme,
  onAnnuler,
  onEnregistrer,
  onRendreFocus,
}: {
  collage: CollageEnAttente | null;
  occupe: boolean;
  erreur: string | null;
  onQuandMeme: () => void;
  onAnnuler: () => void;
  onEnregistrer: (nom: string) => void;
  /** La boîte est fermée : le focus revient au champ du message. */
  onRendreFocus: () => void;
}) {
  const [nom, setNom] = useState("");
  // Garde les comptes du collage pendant l'animation de fermeture ; un autre collage vide le nom.
  const [affiche, setAffiche] = useState(collage);
  if (collage !== null && collage !== affiche) {
    setAffiche(collage);
    setNom("");
  }
  return (
    <Dialog open={collage !== null} onOpenChange={(ouvert) => (ouvert ? null : onAnnuler())}>
      <DialogContent
        showCloseButton={false}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          onRendreFocus();
        }}
      >
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault();
            // La boîte est rendue sous le formulaire du message : sans cela, il partirait aussi.
            event.stopPropagation();
            onEnregistrer(nom);
          }}
        >
          <DialogHeader>
            <DialogTitle>Ce collage ressemble à un tableau</DialogTitle>
            <DialogDescription>
              {affiche
                ? `${affiche.lignes} lignes, ${affiche.colonnes} colonnes. Rien n'a été inséré dans le message.`
                : null}
            </DialogDescription>
          </DialogHeader>
          <label className="grid gap-1 text-body-sm text-ink">
            Nom de la source
            <Input
              value={nom}
              onChange={(event) => setNom(event.target.value)}
              placeholder="ventes_janvier"
              autoComplete="off"
            />
          </label>
          <p role="status" className="min-h-5 text-body-sm text-error-deep">
            {erreur}
          </p>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onAnnuler} disabled={occupe}>
              Annuler
            </Button>
            <Button type="button" variant="outline" onClick={onQuandMeme} disabled={occupe}>
              Coller quand même
            </Button>
            <Button type="submit" disabled={occupe || nom.trim() === ""}>
              Enregistrer comme source
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
