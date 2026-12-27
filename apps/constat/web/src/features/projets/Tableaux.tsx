// Spec 112 : le groupe « Tableaux de bord » de la barre, avec les gestes des supports.
import { LayoutDashboard } from "lucide-react";
import { definirEtatTableau, supprimerTableau, type FicheTableau } from "@/lib/projets";
import { classes, focusRing, lienRubrique } from "@/lib/ui";
import { GroupeObjets } from "./GroupeObjets";

interface Props {
  projet: string;
  /** Tous les tableaux du projet, archivés compris (`ouvrir`). */
  tableaux: readonly FicheTableau[];
  tableauOuvert: string | null;
  onOuvrir: (fiche: FicheTableau) => void;
  /** Relit le projet après une écriture. */
  onChange: () => Promise<void>;
  /** Le tableau archivé ou supprimé était peut-être affiché : son panneau se ferme. */
  onRetire: (tableau: string) => void;
  /** Ouvre le catalogue des trames. */
  onNouveau: () => void;
}

const activite = (fiche: FicheTableau) => fiche.modifie_le;
const idDe = (fiche: FicheTableau) => fiche.tableau;

export function Tableaux({ projet, tableaux, tableauOuvert, onNouveau, ...gestes }: Props) {
  return (
    <GroupeObjets
      projet={projet}
      cle="tableaux"
      titre="Tableaux de bord"
      nom="tableau de bord"
      icone={<LayoutDashboard aria-hidden className="size-4 shrink-0 text-mute" />}
      objets={tableaux}
      idDe={idDe}
      activite={activite}
      ouvert={tableauOuvert}
      ecrire={(id, etat) => definirEtatTableau(projet, id, etat)}
      supprimer={(id) => supprimerTableau(projet, id)}
      entete={
        // Dans l'en-tête : le groupe est replié au départ, et le catalogue doit rester à un clic.
        <button
          type="button"
          aria-label="Nouveau tableau de bord"
          onClick={onNouveau}
          className={classes(
            "shrink-0 rounded-sm px-1 py-1 text-caption text-link hover:underline",
            focusRing,
          )}
        >
          Nouveau
        </button>
      }
      vide={
        <p className="px-2 text-body-sm text-mute">
          {tableaux.length > 0
            ? "Tous les tableaux de bord sont archivés."
            : "Aucun tableau de bord pour l'instant."}{" "}
          <button type="button" className={lienRubrique} onClick={onNouveau}>
            Choisis une trame
          </button>
          , ou demande-le dans la conversation.
        </p>
      }
      {...gestes}
    />
  );
}
