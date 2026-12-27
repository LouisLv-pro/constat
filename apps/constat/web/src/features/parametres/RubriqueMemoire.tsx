import { useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { definirMemoire, ouvrirProjet, type ProjetOuvert } from "@/lib/projets";
import { messageErreur } from "@/lib/ui";
import { useDeclarerBrouillon } from "./ContexteBrouillons";
import { suivreMemoire, type SuiteMemoire } from "./memoire";

interface Props {
  projet: ProjetOuvert;
  onChange: () => Promise<void>;
}

const PLAFOND_AFFICHE = 4000;

/** Rubrique « Mémoire » dans les Paramètres, reliée à la garde des brouillons (spec 48). */
export function RubriqueMemoire({ projet, onChange }: Props) {
  // `base` : la mémoire dont part `texte`, la dernière reprise, ajoutée ou envoyée.
  const [{ texte, base }, setSaisie] = useState({ texte: projet.memoire, base: projet.memoire });
  const [precedente, setPrecedente] = useState(projet.memoire);
  // `fin` : longueur de la saisie avant l'ajout.
  const [avis, setAvis] = useState<{ sorte: SuiteMemoire["avis"]; fin: number } | null>(null);
  const [occupe, setOccupe] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [enregistre, setEnregistre] = useState(false);
  const zone = useRef<HTMLTextAreaElement>(null);
  const curseur = useRef(0);

  if (projet.memoire !== precedente) {
    const suite = suivreMemoire(base, projet.memoire, texte);
    setPrecedente(projet.memoire);
    setSaisie({ texte: suite.texte, base: suite.avis === "conflit" ? base : projet.memoire });
    setAvis(suite.avis && { sorte: suite.avis, fin: texte.length });
  }
  const modifie = texte !== projet.memoire;

  // Un ajout pendant la frappe : le curseur, que le navigateur met à la fin, reprend sa place. Sur
  // la ligne vide qui finissait la saisie, il reste à la fin, pour ne pas écrire dans l'ajout.
  useLayoutEffect(() => {
    const champ = zone.current;
    if (avis?.sorte !== "ajout" || !champ || champ !== document.activeElement) return;
    const ici = curseur.current;
    if (ici === avis.fin && champ.value[ici - 1] === "\n") return;
    champ.setSelectionRange(ici, ici);
  }, [avis]);

  function reprendre() {
    setSaisie({ texte: projet.memoire, base: projet.memoire });
    setAvis(null);
    setErreur(null);
  }

  async function enregistrer(): Promise<boolean> {
    setOccupe(true);
    setErreur(null);
    try {
      // Relue : l'agent a pu retenir une note, dans une autre conversation, sans que rien ne le dise.
      const { memoire } = await ouvrirProjet(projet.id);
      const suite = suivreMemoire(base, memoire, texte);
      if (suite.avis === "conflit" && memoire !== projet.memoire) {
        // Un conflit pas encore affiché : la relecture du projet le montre, rien n'est écrit.
        await onChange();
        return false;
      }
      await definirMemoire(projet.id, suite.texte);
      // Sur la saisie du moment : elle a pu continuer, ou recevoir déjà la note, pendant l'envoi.
      setSaisie((s) => ({
        texte: suivreMemoire(s.base, memoire, s.texte).texte,
        base: suite.texte,
      }));
      setAvis(null);
      await onChange();
      setEnregistre(true);
      return true;
    } catch (e) {
      setErreur(messageErreur(e));
      return false;
    } finally {
      setOccupe(false);
    }
  }

  useDeclarerBrouillon("memoire", {
    modifie,
    enregistrer,
    abandonner: reprendre,
  });

  return (
    <>
      {texte.trim() === "" ? (
        <p className="text-body-sm text-mute">
          La mémoire garde les préférences et les décisions d'analyse du projet. L'agent la relit à
          chaque conversation et y ajoute les préférences que tu lui dis.
        </p>
      ) : null}
      <Textarea
        ref={zone}
        value={texte}
        onChange={(event) => {
          const { value } = event.target;
          setSaisie((s) => ({ ...s, texte: value }));
          setEnregistre(false);
        }}
        onSelect={(event) => {
          curseur.current = event.currentTarget.selectionStart;
        }}
        aria-label="Mémoire du projet"
        aria-invalid={erreur !== null}
        aria-describedby={erreur ? "erreur-memoire" : undefined}
        placeholder="Une note par ligne."
        className="min-h-80 text-body-sm"
      />
      <div className="flex items-center gap-2">
        <Button
          type="button"
          variant="outline"
          disabled={occupe || !modifie}
          onClick={() => void enregistrer()}
        >
          Enregistrer la mémoire
        </Button>
        <span className="text-caption text-mute" aria-label="Taille de la mémoire">
          {texte.length} / {PLAFOND_AFFICHE}
        </span>
        {enregistre && !modifie ? (
          <span role="status" className="text-caption text-mute">
            Enregistré
          </span>
        ) : null}
      </div>
      {modifie && avis?.sorte === "ajout" ? (
        <p role="status" className="text-body-sm text-mute">
          La mémoire a été complétée pendant ta saisie : les lignes ajoutées sont à la fin du texte.
        </p>
      ) : null}
      {modifie && avis?.sorte === "conflit" ? (
        <div
          role="alert"
          className="grid justify-items-start gap-2 rounded-sm bg-warning-soft p-3 text-body-sm text-warning-deep"
        >
          <p>
            La mémoire enregistrée a changé pendant ta saisie. « Enregistrer la mémoire » la
            remplace par ton texte.
          </p>
          <Button type="button" variant="outline" size="sm" onClick={reprendre}>
            Reprendre la version enregistrée
          </Button>
        </div>
      ) : null}
      {erreur ? (
        <p id="erreur-memoire" role="alert" className="text-body-sm text-error-deep">
          {erreur}
        </p>
      ) : null}
    </>
  );
}
