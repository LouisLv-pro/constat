import { memo, useDeferredValue, useEffect, useId, useRef, useState } from "react";
import { Check, MoreHorizontal, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useActionApresMenu } from "@/components/useActionApresMenu";
import { DessinHorsSupport, GardeDessin, useTaille } from "@/features/chat/DessinHorsSupport";
import { BlocRequeteSql } from "@/features/support/BlocRequeteSql";
import { tableauEnCsv } from "@/features/support/preuves";
import { TableauAnalyse } from "@/features/support/TableauAnalyse";
import type { DonneesTableau, Graphique, Polarite } from "@/features/visionneuse/types";
import type { VignetteLue } from "@/lib/projets";
import { classes, focusRing } from "@/lib/ui";
import {
  dimensionner,
  HAUTEUR_CASE_MAX,
  hauteurMinimale,
  LEGENDE_ANNEAU,
  variablesChiffre,
} from "./grille";

interface Props {
  vignette: VignetteLue;
  gridColumn: string;
  gridRow: string;
  /** Au moins un filtre retient une partie des données. */
  filtree: boolean;
  /** Prépare le message de correction dans la saisie, sans l'envoyer. Absent : rien à corriger ici. */
  onCorriger?: (demande: string) => void;
}

/** Une vignette : ce qui lui arrive ne touche pas les autres. */
export const Vignette = memo(function Vignette({
  vignette,
  gridColumn,
  gridRow,
  filtree,
  onCorriger,
}: Props) {
  const { titre, mentions } = vignette;
  const idTitre = useId();
  return (
    <figure
      aria-labelledby={idTitre}
      className="relative flex min-w-0 flex-col gap-2 rounded-md border border-hairline bg-canvas p-4"
      style={{ gridColumn, gridRow }}
    >
      <figcaption className="grid gap-1">
        <div className="flex items-start gap-2">
          <h3
            id={idTitre}
            title={titre}
            className="line-clamp-2 min-w-0 flex-1 py-1 text-body-sm-strong wrap-break-word text-ink"
          >
            {titre}
          </h3>
          <MenuVignette vignette={vignette} />
        </div>
        {mentions.length > 0 ? (
          <ul className="grid gap-0.5 text-caption text-body">
            {mentions.map(({ code, texte }) => (
              <li key={`${code}-${texte}`}>{texte}</li>
            ))}
          </ul>
        ) : null}
      </figcaption>
      <Corps vignette={vignette} filtree={filtree} onCorriger={onCorriger} />
    </figure>
  );
});

function Corps({
  vignette,
  filtree,
  onCorriger,
}: Pick<Props, "vignette" | "filtree" | "onCorriger">) {
  const { etat, erreur, graphique, titre } = vignette;
  if (etat === "erreur") {
    const demande = erreur?.demande;
    return (
      <div className="grid justify-items-start gap-2">
        <p className="flex items-start gap-1.5 text-body-sm text-ink">
          <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning-deep" />
          <span className="min-w-0 wrap-break-word">
            {erreur?.texte ?? "Cette vignette n'a pas pu être calculée."}
          </span>
        </p>
        {demande && onCorriger ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-label={`Demander la correction : ${titre}`}
            onClick={() => onCorriger(demande)}
          >
            Demander la correction
          </Button>
        ) : null}
      </div>
    );
  }
  if (etat === "vide" || !graphique) {
    return (
      <p className="grid flex-1 place-content-center text-center text-body-sm text-mute">
        {filtree ? "Aucune donnée pour ces filtres" : "Aucune donnée"}
      </p>
    );
  }
  return (
    <GardeDessin donnees={vignette}>
      {graphique.composition === "tableau" ? (
        <DessinTableau donnees={graphique.donnees} titre={vignette.titre} />
      ) : (
        <Dessin graphique={graphique} polarite={vignette.polarite} titre={vignette.titre} />
      )}
    </GardeDessin>
  );
}

function DessinTableau({ donnees, titre }: { donnees: DonneesTableau; titre: string }) {
  const { colonnes, lignes, restantes } = donnees;
  return (
    <div className="relative flex-1" style={{ minHeight: hauteurMinimale("tableau") }}>
      <div className="absolute inset-0 flex flex-col gap-1">
        <TableauAnalyse
          colonnes={colonnes}
          lignes={lignes}
          legende={titre}
          avecCopie={false}
          replie={false}
          remplit
        />
        {restantes > 0 ? (
          <p className="text-caption text-mute">
            {restantes > 1 ? `Et ${restantes} autres lignes.` : "Et une autre ligne."}
          </p>
        ) : null}
      </div>
    </div>
  );
}

/** Le dessin prend la place que la grille lui laisse ; ce qui n'y tient pas défile dans la vignette. */
function Dessin({
  graphique,
  polarite,
  titre,
}: {
  graphique: Graphique;
  polarite: Polarite | null;
  titre: string;
}) {
  const cadre = useRef<HTMLDivElement>(null);
  // Différée : pendant un redimensionnement, le séparateur ne traîne pas derrière douze dessins.
  const taille = useDeferredValue(useTaille(cadre));
  const mesuree = taille.largeur > 0 && taille.hauteur > 0;
  const { echelle, largeur, hauteur, tropLarge, tropHaut } = dimensionner(graphique, taille);
  return (
    <div className="relative flex-1" style={{ minHeight: hauteurMinimale(graphique.composition) }}>
      <div
        ref={cadre}
        className={classes(
          "absolute inset-0 overflow-auto rounded-sm",
          focusRing,
          // Un bord fondu dit que le dessin continue.
          mesuree && tropLarge && "scroll-fade-x",
          mesuree && tropHaut && !tropLarge && "scroll-fade-y",
        )}
        // Un cadre qui défile s'atteint au clavier.
        {...(mesuree && (tropLarge || tropHaut)
          ? { tabIndex: 0, role: "group", "aria-label": `${titre}, à faire défiler` }
          : {})}
      >
        {mesuree ? (
          <DessinHorsSupport
            graphique={graphique}
            polarite={polarite}
            largeur={largeur}
            hauteur={hauteur}
            echelle={echelle}
            legendeAnneau={LEGENDE_ANNEAU}
            hauteurCaseMax={HAUTEUR_CASE_MAX}
            variables={variablesChiffre(graphique, largeur)}
          />
        ) : null}
      </div>
    </div>
  );
}

function MenuVignette({ vignette }: { vignette: VignetteLue }) {
  const { titre, colonnes, lignes } = vignette;
  const [calcul, setCalcul] = useState(false);
  const [copie, setCopie] = useState(false);
  const minuteur = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(minuteur.current), []);
  const { declencheur, apres, surFermeture } = useActionApresMenu();

  function copier() {
    void navigator.clipboard
      .writeText(tableauEnCsv(lignes, colonnes))
      .then(() => {
        setCopie(true);
        window.clearTimeout(minuteur.current);
        minuteur.current = window.setTimeout(() => setCopie(false), 1500);
      })
      .catch(() => undefined);
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            ref={declencheur}
            type="button"
            variant="ghost"
            size="icon-sm"
            aria-label={`Actions : ${titre}`}
          >
            {copie ? <Check aria-hidden /> : <MoreHorizontal aria-hidden />}
          </Button>
        </DropdownMenuTrigger>
        {/* En sombre, le menu a le fond de la vignette qu'il couvre : un filet le détache. */}
        <DropdownMenuContent
          align="end"
          className="w-auto min-w-48 dark:border dark:border-hairline"
          onCloseAutoFocus={surFermeture}
        >
          <DropdownMenuItem onSelect={() => apres(() => setCalcul(true))}>
            Voir le calcul
          </DropdownMenuItem>
          <DropdownMenuItem disabled={lignes.length === 0} onSelect={copier}>
            Copier en CSV
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <span role="status" className="sr-only">
        {copie ? "Copié" : ""}
      </span>
      <Dialog open={calcul} onOpenChange={setCalcul}>
        <DialogContent className="max-h-dvh overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <DialogTitle>{titre}</DialogTitle>
            <DialogDescription>
              {vignette.description || "Cette requête n'a pas de description."}
            </DialogDescription>
          </DialogHeader>
          {vignette.sql ? (
            <BlocRequeteSql sql={vignette.sql} ouvertParDefaut />
          ) : (
            <p className="text-body-sm text-body">
              La requête n'est pas montrée : le masquage des colonnes sensibles ne sait pas la
              récrire.
            </p>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
