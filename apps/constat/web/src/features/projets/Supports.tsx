// Spec 70 : le groupe « Supports » de la barre.
import { FileText } from "lucide-react";
import { definirEtatSupport, supprimerSupport, type FicheSupport } from "@/lib/projets";
import { GroupeObjets } from "./GroupeObjets";

interface Props {
  projet: string;
  /** Tous les supports du projet, archivés compris (`ouvrir`). */
  supports: FicheSupport[];
  supportOuvert: string | null;
  onOuvrir: (fiche: FicheSupport) => void;
  /** Relit le projet après une écriture. */
  onChange: () => Promise<void>;
  /** Le support archivé ou supprimé était affiché : sa vue se ferme. */
  onRetire: (support: string) => void;
  /** Lance l'action, après confirmation si le support ouvert a une édition à perdre. */
  avantSortieEdition?: (action: () => void) => void;
}

const activite = (fiche: FicheSupport) => fiche.publie_le ?? "";
const idDe = (fiche: FicheSupport) => fiche.support;

export function Supports({ projet, supports, supportOuvert, ...gestes }: Props) {
  return (
    <GroupeObjets
      projet={projet}
      cle="supports"
      titre="Supports"
      nom="support"
      icone={<FileText aria-hidden className="size-4 shrink-0 text-mute" />}
      objets={supports}
      idDe={idDe}
      activite={activite}
      ouvert={supportOuvert}
      ecrire={(id, etat) => definirEtatSupport(projet, id, etat)}
      supprimer={(id) => supprimerSupport(projet, id)}
      vide={<p className="px-2 text-body-sm text-mute">Aucun support pour l'instant.</p>}
      {...gestes}
    />
  );
}
