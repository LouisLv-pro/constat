import { BoutonsAvis } from "@/features/chat/BoutonsAvis";
import { donnerAvis } from "@/lib/projets";

interface Props {
  projet: string;
  support: string;
  version: number;
}

/**
 * Avis pouce haut / pouce bas dans l'en-tête d'un support (spec 32).
 * La clé par version réinitialise l'état quand l'utilisateur change de support ou de version.
 */
export function AvisSupport({ projet, support, version }: Props) {
  return (
    <div className="ml-auto">
      <BoutonsAvis
        key={`${projet}/${support}/${version}`}
        mode="modale"
        sujet={`le support ${support} v${version}`}
        onEnvoyer={({ avis, motif }) =>
          donnerAvis({
            projet,
            avis,
            cible: "support",
            support,
            version,
            motif,
          })
        }
      />
    </div>
  );
}
